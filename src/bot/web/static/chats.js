// Eski sohbetler yalnız bu tarayıcıda durur, sunucuya gitmez. Kişi ve bot başına ayrı tutulur.

const LIMIT = 30; // Tarayıcının yeri sınırlı; bot başına son 30 soru kalır.
const PREFIX = "chat";

// Saklanan metin değiştirilmiş olabilir; cevapta kullanılanlar dışında hiçbir şey sayfaya konmaz.
// data-question, data-reply ve cevap kutusu bilerek yok: eski tur yalnız gösterilir, günler önceki
// soru yeni sorunun anlamını değiştirmesin.
const TAGS = new Set("div p span ul li form input button svg path".split(" "));
const ATTRIBUTES = new Set(
  "class type name value aria-label aria-hidden viewBox d".split(" "),
);

const keyOf = (user, bot) => `${PREFIX}:${user}:${bot}`;

function safeNodes(html) {
  const { body } = new DOMParser().parseFromString(html, "text/html");
  for (const element of body.querySelectorAll("*")) {
    if (!TAGS.has(element.localName) || element.matches(".ask")) element.remove();
    for (const { name } of [...element.attributes]) if (!ATTRIBUTES.has(name)) element.removeAttribute(name);
  }
  return [...body.childNodes];
}

function read(key) {
  try {
    const turns = JSON.parse(localStorage.getItem(key));
    return Array.isArray(turns) ? turns.filter((turn) => turn?.question && turn.reply) : [];
  } catch {
    return []; // Bozuk kayıt ya da kapalı depo: sohbet boş başlar.
  }
}

// [{ question, nodes }], eskiden yeniye.
export function savedTurns(user, bot) {
  return read(keyOf(user, bot)).map(({ question, reply }) => ({
    question: String(question),
    nodes: safeNodes(String(reply)),
  }));
}

export function saveTurn(user, bot, question, reply) {
  const turns = [...read(keyOf(user, bot)), { question, reply }].slice(-LIMIT);
  while (turns.length) {
    try {
      return localStorage.setItem(keyOf(user, bot), JSON.stringify(turns));
    } catch {
      turns.shift(); // Yer dolduysa en eskisi gider.
    }
  }
}

export function forgetChat(user, bot) {
  try {
    localStorage.removeItem(keyOf(user, bot));
  } catch {
    // Depo kapalıysa saklanan sohbet de yoktur.
  }
}

// Silinen ya da artık kişiye açık olmayan botun sohbeti geride kalmaz.
export function forgetOtherBots(user, bots) {
  const kept = new Set(bots.map((bot) => keyOf(user, bot)));
  let keys = [];
  try {
    keys = Object.keys(localStorage);
  } catch {
    return; // Depo kapalıysa silinecek sohbet de yoktur.
  }
  for (const key of keys) {
    if (key.startsWith(keyOf(user, "")) && !kept.has(key)) localStorage.removeItem(key);
  }
}
