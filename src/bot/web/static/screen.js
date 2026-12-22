const turns = document.querySelector("#turns");
const turnTemplate = document.querySelector("#turn");
const paper = document.querySelector("#document");
const { user, bot } = document.body.dataset;
const WAITING_QUESTION = "waiting-question";

async function send(action, fields) {
  const body = new URLSearchParams({ user, bot });
  for (const [name, value] of fields) body.append(name, value);
  const response = await fetch(action, { method: "POST", body });
  if (!response.headers.get("content-type")?.startsWith("text/html")) throw new Error();
  return response.text();
}

// Kişi ve bot sayfadan gelir; form yalnız soruyu, netleştirmede bir de önceki soruyu taşır.
async function ask(form) {
  const box = form.elements.question;
  const question = box.value.trim();
  if (!question || document.body.dataset.waiting) return;
  box.value = question;
  const fields = [...new FormData(form)];

  const turn = turnTemplate.content.cloneNode(true).firstElementChild;
  turn.querySelector(".question").textContent = question;
  turns.append(turn);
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
  turn.scrollIntoView({ block: "end" });
  (reply.querySelector("textarea") ?? document.querySelector("#ask textarea")).focus();
}

// Ana ekrandaki soru, seçilen botun sayfası açılınca sorulur. Adrese yazılmaz.
function start(form) {
  const question = form.elements.question.value.trim();
  if (!question) return;
  sessionStorage.setItem(WAITING_QUESTION, question);
  location.href = `/?user=${user}&bot=${form.elements.bot.value}`;
}

function markSource(button) {
  document.querySelector(".sources [aria-current]")?.removeAttribute("aria-current");
  button?.setAttribute("aria-current", "true");
}

async function openSource(form, button) {
  const fields = [...new FormData(form, button)];
  const moving = paper.contains(form);
  try {
    paper.innerHTML = await send("/source", fields);
  } catch {
    paper.innerHTML =
      '<header class="bar"><h2>Belge açılamadı</h2><div class="tools"><button class="button close">Kapat</button></div></header>';
  }
  paper.hidden = false;
  markSource(moving ? null : button);
  paper.querySelector("mark, .marked")?.scrollIntoView({ block: "center" });
}

function closeSource() {
  const opener = document.querySelector(".sources [aria-current]");
  paper.hidden = true;
  markSource(null);
  (opener ?? document.querySelector("#ask textarea")).focus();
}

// Konuşma silinmesin diye sayfa yenilenmez; yalnız sabitlemeyi gösteren yerler değişir.
async function pin(form, button) {
  await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form, button)) });
  const label = button.getAttribute("aria-label");
  const page = new DOMParser().parseFromString(await (await fetch(location.href)).text(), "text/html");
  for (const part of document.querySelectorAll("[data-fresh]")) {
    part.replaceWith(page.querySelector(`[data-fresh="${part.dataset.fresh}"]`));
  }
  document.querySelector(`.pin [aria-label="${CSS.escape(label)}"]`)?.focus();
}

const HANDLERS = { ask: (form) => (form.id === "start" ? start(form) : ask(form)), source: openSource, pin };

document.addEventListener("submit", (event) => {
  const handler = HANDLERS[event.target.className];
  if (!handler) return;
  event.preventDefault();
  handler(event.target, event.submitter);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && paper && !paper.hidden) closeSource();
  const sends = event.key === "Enter" && !event.shiftKey && !event.isComposing;
  if (sends && event.target.matches(".ask textarea")) {
    event.preventDefault();
    event.target.form.requestSubmit();
  }
});

document.addEventListener("click", (event) => {
  if (event.target.closest(".close")) closeSource();
});

document.querySelector("#user")?.addEventListener("change", (event) => event.target.form.submit());

document.querySelector(".picker select")?.addEventListener("change", (event) => {
  const shape = document.querySelector(`.bots [data-bot="${event.target.value}"] .shape`);
  document.querySelector(".picker .shape").replaceWith(shape.cloneNode(true));
});

// Yükleme uzun sürebilir; düğme bekletildiğini söyler ve ikinci kez basılamaz.
document.querySelector("form[data-busy]")?.addEventListener("submit", (event) => {
  const button = event.target.querySelector("button.main");
  button.disabled = true;
  button.textContent = event.target.dataset.busy;
});

const waiting = sessionStorage.getItem(WAITING_QUESTION);
const mainForm = document.querySelector("#ask");
if (waiting && mainForm) {
  sessionStorage.removeItem(WAITING_QUESTION);
  mainForm.elements.question.value = waiting;
  mainForm.requestSubmit();
}
