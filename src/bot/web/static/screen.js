import { forgetChat, forgetOtherBots, savedTurns, saveTurn } from "./chats.js";
import { Conversation } from "./conversation.js";
import { NotAPhoto, readPhoto } from "./photo.js";
import { NoMicrophone, startDictation, transcribe } from "./voice.js";

const turns = document.querySelector("#turns");
const turnTemplate = document.querySelector("#turn");
const paper = document.querySelector("#document");
const { user, bot } = document.body.dataset;
// Dar ekranda belge sohbetin üstünü örter, kendiliğinden açılmaz.
const wide = matchMedia("(width > 1080px)");
const WAITING_QUESTION = "waiting-question";
const WAITING_TALK = "waiting-talk";
const NOT_THIS_BOT = "not-this-bot";

async function send(action, fields) {
  const body = new URLSearchParams({ user, bot });
  for (const [name, value] of fields) body.append(name, value);
  const response = await fetch(action, { method: "POST", body });
  if (!response.headers.get("content-type")?.startsWith("text/html")) throw new Error();
  return response.text();
}

function addTurn(question) {
  const turn = turnTemplate.content.cloneNode(true).firstElementChild;
  turn.querySelector(".question").textContent = question;
  turns.append(turn);
  return turn;
}

function showSavedTurns() {
  for (const { question, nodes } of savedTurns(user, bot)) {
    addTurn(question).querySelector(".reply").replaceChildren(...nodes);
  }
  turns.lastElementChild?.scrollIntoView({ block: "end" });
  turns.setAttribute("aria-live", "polite"); // Eski cevaplar ekran okuyucuya baştan okunmasın.
}

function forget(form) {
  forgetChat(user, bot);
  turns.replaceChildren();
  paper.hidden = true;
  form.closest("dialog").close();
  mainForm.elements.question.focus();
}

// Sunucu konuşmayı kaydetmez: önceki soru ve cevap bu sayfadan alınır, yeni soruyla gider.
// Sayfa yenilenince geri gelen eski turlar önceki soru sayılmaz (chats.js).
function earlierTurn() {
  const last = [...turns.querySelectorAll(".answer[data-question]")].at(-1);
  return last ? [["earlier_question", last.dataset.question], ["earlier_reply", last.dataset.reply]] : [];
}

// Kişi ve bot sayfadan gelir. Netleştirme kutusu önceki soruyu kendi alanlarında taşır.
// Cevabın ekrandaki yerini döndürür.
async function ask(form) {
  const box = form.elements.question;
  const question = box.value.trim();
  if (!question || document.body.dataset.waiting) return;
  tell(form, "");
  box.value = question;
  const fields = [...new FormData(form), ...(form.id ? earlierTurn() : [])];

  const turn = addTurn(question);
  const answering = turn.querySelector(".routed");
  if (answering) answering.hidden = question !== routed;
  routed = null;
  if (form.id) box.value = "";
  else form.remove();
  turn.scrollIntoView({ block: "end" });

  const reply = turn.querySelector(".reply");
  document.body.dataset.waiting = "true";
  try {
    reply.innerHTML = await send("/ask", fields);
  } catch {
    reply.innerHTML =
      '<div class="answer is-error"><p class="text">Cevap alınamadı. Yeniden sormayı dene.</p></div>';
  } finally {
    delete document.body.dataset.waiting;
  }
  const answered = reply.querySelector(".answer:not(.is-error)");
  if (answered && turn.isConnected) saveTurn(user, bot, question, reply.innerHTML);
  if (wide.matches) reply.querySelector(".is-unconfirmed .source button")?.click();
  turn.scrollIntoView({ block: "end" });
  if (!conversation?.running) (reply.querySelector("textarea") ?? mainForm.elements.question).focus();
  return reply;
}

const everyBot = () => [...document.querySelectorAll(".bots li")].map((row) => row.dataset.bot);

// Ana ekrandaki soru, belgesi uyan botun sohbetinde sorulur. Birkaç bot uyuyorsa kişi seçer.
async function start(form, talking = false) {
  const question = form.elements.question.value.trim();
  if (!question || document.body.dataset.waiting) return;
  document.body.dataset.waiting = "true";
  tell(form, "Doğru bot aranıyor…", { hint: true });
  let bots = [];
  let text = "Bu soruya uyan bir bot bulamadım. Hangisine sorayım?";
  try {
    const response = await fetch("/find-bot", { method: "POST", body: new URLSearchParams({ user, question }) });
    if (!response.ok) throw new Error();
    bots = (await response.json()).bots.map(String);
    if (bots.length > 1) text = `${bots.length === 2 ? "İki" : "Üç"} botta da bununla ilgili belge var. Hangisine sorayım?`;
  } catch {
    text = "Doğru botu arayamadım. Hangisine sorayım?";
  }
  delete document.body.dataset.waiting;
  tell(form, "");
  if (bots.length === 1) return openTalk(bots[0], question, talking);
  choice = { text, bots: bots.length ? bots : everyBot(), talking };
  showChoice();
  document.querySelector(".bots li:not([hidden]) a").focus();
}

// Seçim beklenirken listede yalnız uygun botlar durur, basılan bota soru da gider.
let choice = null;

function showChoice() {
  const list = document.querySelector(".bots");
  const rows = new Map([...list.children].map((row) => [row.dataset.bot, row]));
  for (const [id, row] of rows) row.hidden = !choice.bots.includes(id);
  list.append(...choice.bots.map((id) => rows.get(id)).filter(Boolean));
  document.querySelector("#choice").textContent = choice.text;
}

// Soru adrese yazılmaz.
function openTalk(chosen, question, talking) {
  sessionStorage.setItem(WAITING_QUESTION, question);
  if (talking) sessionStorage.setItem(WAITING_TALK, "true");
  location.href = `/?user=${user}&bot=${chosen}`;
}

function askElsewhere(question) {
  sessionStorage.setItem(WAITING_QUESTION, question);
  sessionStorage.setItem(NOT_THIS_BOT, bot);
  location.href = `/?user=${user}`;
}

function markSource(button) {
  document.querySelector(".sources [aria-current]")?.removeAttribute("aria-current");
  button?.setAttribute("aria-current", "true");
}

// PDF kaynağında önce sayfanın resmi görünür. Önceki ve sonraki yere geçerken seçilen görünüm kalır.
let showingText = false;

function showText(on) {
  showingText = on;
  const view = paper.querySelector(".view");
  if (view) {
    view.setAttribute("aria-pressed", String(on));
    paper.querySelector(".sheet").hidden = on;
    paper.querySelector(".reading").hidden = !on;
  }
  scrollToMark();
}

function scrollToMark() {
  const mark = paper.querySelector(":is(.sheet, .reading):not([hidden]) :is(rect, mark, .marked)");
  mark?.scrollIntoView({ block: "center", inline: "start" });
}

const NOT_OPENED =
  '<header class="bar"><h2>Belge açılamadı</h2><div class="tools"><button class="button close">Kapat</button></div></header>';

async function openSource(form, button) {
  const fields = [...new FormData(form, button)];
  const moving = paper.contains(form);
  try {
    paper.innerHTML = await send("/source", fields);
  } catch {
    paper.innerHTML = "";
  }
  // Eski cevabın belgesi kaldırılmış ya da kişiye kapanmış olabilir; sunucu nedenini yazar.
  if (!paper.querySelector(".bar")) paper.insertAdjacentHTML("afterbegin", NOT_OPENED);
  paper.hidden = false;
  markSource(moving ? null : button);
  showText(moving && showingText);
}

function toggle(button) {
  const on = button.getAttribute("aria-pressed") !== "true";
  button.setAttribute("aria-pressed", String(on));
  return on;
}

function closeSource() {
  const opener = document.querySelector(".sources [aria-current]");
  paper.hidden = true;
  markSource(null);
  (opener ?? mainForm.elements.question).focus();
}

// Konuşma silinmesin diye sayfa yenilenmez; yalnız sabitlemeyi gösteren yerler değişir.
async function pin(form, button) {
  await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form, button)) });
  const label = button.getAttribute("aria-label");
  const page = new DOMParser().parseFromString(await (await fetch(location.href)).text(), "text/html");
  for (const part of document.querySelectorAll("[data-fresh]")) {
    part.replaceWith(page.querySelector(`[data-fresh="${part.dataset.fresh}"]`));
  }
  if (choice) showChoice();
  document.querySelector(`.pin [aria-label="${CSS.escape(label)}"]`)?.focus();
}

const HANDLERS = { ask: (form) => (form.id === "start" ? start(form) : ask(form)), source: openSource, pin, forget };

document.addEventListener("submit", (event) => {
  const handler = HANDLERS[event.target.className];
  if (!handler) return;
  event.preventDefault();
  handler(event.target, event.submitter);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (paper && !paper.hidden) closeSource();
    else conversation?.end();
  }
  const sends = event.key === "Enter" && !event.shiftKey && !event.isComposing;
  if (sends && event.target.matches(".ask textarea")) {
    event.preventDefault();
    event.target.form.requestSubmit();
  }
});

document.addEventListener("click", (event) => {
  if (event.target.closest(".close")) closeSource();
  if (event.target.closest(".elsewhere")) {
    askElsewhere(event.target.closest(".turn").querySelector(".question").textContent);
  }
  const row = choice && event.target.closest(".bots a");
  const question = startForm?.elements.question.value.trim();
  if (row && question && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    openTalk(row.parentElement.dataset.bot, question, choice.talking);
  }
  const view = event.target.closest(".view");
  if (view) showText(toggle(view));
  const sheet = event.target.closest(".sheet");
  if (sheet) {
    toggle(sheet);
    scrollToMark();
  }
});

const side = document.querySelector("#side");
const person = document.querySelector("#user");
person?.addEventListener("change", (event) => event.target.form.submit());
// Geri dönünce tarayıcı son seçilen kişiyi geri koyar; sayfa ise öncekinindir.
addEventListener("pageshow", () => {
  if (person) person.value = user;
  side.hidePopover();
});
// Telefon yan çevrilince panel yeniden sol sütun olur; açık kalırsa sayfanın üstünü örter.
matchMedia("(max-width: 720px)").addEventListener("change", () => side.hidePopover());

document.querySelector("#find")?.addEventListener("input", (event) => {
  const lower = (text) => text.toLocaleLowerCase("tr");
  const words = lower(event.target.value).split(/\s+/);
  const rows = [...document.querySelectorAll(".bots li")];
  for (const row of rows) row.hidden = !words.every((word) => lower(row.textContent).includes(word));
  document.querySelector("#none").hidden = rows.some((row) => !row.hidden);
});

// Yükleme uzun sürebilir; düğme bekletildiğini söyler ve ikinci kez basılamaz.
document.querySelector("form[data-busy]")?.addEventListener("submit", (event) => {
  const button = event.target.querySelector("button.main");
  button.disabled = true;
  button.textContent = event.target.dataset.busy;
});

function tell(form, message, { hint = false } = {}) {
  form.querySelector(".problem, .hint")?.remove();
  if (!message) return;
  const line = Object.assign(document.createElement("p"), { className: hint ? "hint" : "problem", textContent: message });
  line.setAttribute("role", hint ? "status" : "alert");
  form.append(line);
}

// Fotoğraftaki yazı da dikte gibi kutuya eklenir, gönderilmez: yanlış okunan değer düzeltilebilsin.
function setUpPhotos(button) {
  const form = button.form;
  const box = form.elements.question;
  const others = form.querySelectorAll(".voices button, .send");
  const menu = form.querySelector(".photos");
  const [, gallery] = menu.querySelectorAll("input");

  // Bilgisayarda "çek" de dosya penceresi açar; orada seçenek sorulmaz.
  button.addEventListener("click", () => {
    if (matchMedia("(pointer: coarse)").matches) menu.showPopover();
    else gallery.click();
  });

  async function add(file) {
    const text = await readPhoto(file);
    if (!text) return tell(form, "Fotoğrafta okunur yazı bulamadım.");
    const all = [box.value.trim(), text].filter(Boolean).join("\n");
    box.value = all.slice(0, box.maxLength);
    if (all.length > box.maxLength) tell(form, "Yazı sığmadı, sonu eksik. Gerekmeyeni sil.");
    else tell(form, "Yazıyı fotoğrafla karşılaştır, sorunu ekleyip gönder.", { hint: true });
  }

  menu.addEventListener("change", async ({ target }) => {
    const [file] = target.files;
    target.value = ""; // Aynı fotoğraf yeniden seçilebilsin.
    menu.hidePopover();
    if (!file) return;
    tell(form, "Fotoğraf okunuyor…", { hint: true });
    const usable = [...others].filter((other) => !other.disabled);
    usable.forEach((other) => (other.disabled = true));
    try {
      await add(file);
    } catch (error) {
      tell(form, error instanceof NotAPhoto ? "Bu dosya fotoğraf olarak açılamadı." : "Fotoğraf okunamadı.");
    }
    usable.forEach((other) => (other.disabled = false));
    box.focus();
  });
}

// Dikte yazıyı kutuya ekler, göndermez: yanlış duyulan söz düzeltilebilsin.
function setUpDictation(button) {
  const form = button.form;
  const box = form.elements.question;
  const converse = form.querySelector(".converse");
  let stop = null;

  async function finish() {
    if (!stop) return;
    const current = stop;
    stop = null;
    button.disabled = true;
    converse.disabled = false;
    button.setAttribute("aria-pressed", "false");
    try {
      const text = await transcribe(await current());
      if (text) box.value = [box.value.trim(), text].filter(Boolean).join(" ");
      else tell(form, "Anlayamadım, yeniden dene.");
    } catch {
      tell(form, "Ses yazıya çevrilemedi.");
    }
    button.disabled = false;
    box.focus();
  }

  button.addEventListener("click", async () => {
    if (stop) return finish();
    tell(form, "");
    button.disabled = true;
    try {
      stop = await startDictation(finish);
      converse.disabled = true; // Mikrofonu aynı anda tek özellik kullanır.
      button.setAttribute("aria-pressed", "true");
    } catch (error) {
      tell(form, error instanceof NoMicrophone ? "Mikrofona izin verilmedi." : "Kayıt başlatılamadı.");
    }
    button.disabled = false;
  });
}

function setUpConversation(section) {
  return new Conversation(
    section,
    async (question) => {
      // Bot bir şey sorduysa söylenen, o sorunun cevabıdır.
      const form = turns.querySelector(".turn:last-child .ask") ?? mainForm;
      form.elements.question.value = question;
      const reply = await ask(form);
      return JSON.parse(reply.querySelector(".answer").dataset.speech ?? '["Cevap alınamadı."]');
    },
    (failure) => {
      mainForm.hidden = false;
      tell(mainForm, failure);
      mainForm.elements.question.focus();
    },
  );
}

// Ana ekranda söylenen soru botu bulur, konuşma o botun sohbetinde sürer.
function setUpHomeConversation(section) {
  const home = new Conversation(
    section,
    async (question) => {
      startForm.elements.question.value = question;
      await start(startForm, true);
      home.end();
    },
    (failure) => {
      startForm.hidden = false;
      tell(startForm, failure);
      (choice ? document.querySelector(".bots li:not([hidden]) a") : startForm.elements.question).focus();
    },
  );
  return home;
}

function talk(question) {
  const form = mainForm ?? startForm;
  tell(form, "");
  form.hidden = true;
  conversation.start(question);
}

const takeWaiting = (key) => {
  const value = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  return value;
};

const mainForm = document.querySelector("#ask");
const startForm = document.querySelector("#start");
const section = document.querySelector("#conversation");
const conversation = section && (mainForm ? setUpConversation(section) : setUpHomeConversation(section));
const dictate = document.querySelector(".dictate");
if (dictate) setUpDictation(dictate);
const photo = document.querySelector(".photo");
if (photo) setUpPhotos(photo);
document.querySelector(".converse")?.addEventListener("click", () => talk());

if (user) {
  const links = [...document.querySelectorAll('nav a[href*="bot="]')];
  forgetOtherBots(user, links.map((link) => new URL(link.href).searchParams.get("bot")));
}
if (turns) showSavedTurns();
// Ana ekrandan gelen soru; altında cevaplayan bot ve "Başka bota sor" yazar.
let routed = mainForm && takeWaiting(WAITING_QUESTION);
if (mainForm) {
  if (takeWaiting(WAITING_TALK)) talk(routed);
  else if (routed) {
    mainForm.elements.question.value = routed;
    mainForm.requestSubmit();
  }
}
const refused = startForm && takeWaiting(NOT_THIS_BOT);
if (refused) {
  startForm.elements.question.value = takeWaiting(WAITING_QUESTION);
  choice = { text: "Hangi bota sorayım?", bots: everyBot().filter((id) => id !== refused), talking: false };
  showChoice();
}
