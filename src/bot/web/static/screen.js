// Soruyu sayfa yenilenmeden gönderir ve gelen cevabı konuşmanın sonuna ekler.
const mainForm = document.querySelector("#ask");
const turns = document.querySelector("#turns");
const turnTemplate = document.querySelector("#turn");

document.querySelector("#user")?.addEventListener("change", (event) => event.target.form.submit());

document.addEventListener("keydown", (event) => {
  const sends = event.key === "Enter" && !event.shiftKey && !event.isComposing;
  if (sends && event.target.matches(".ask textarea")) {
    event.preventDefault();
    event.target.form.requestSubmit();
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches(".ask")) return;
  event.preventDefault();
  const box = form.elements.question;
  const question = box.value.trim();
  if (!question || document.body.dataset.waiting) return;

  // Netleştirme formunda kişi ve bot yazmaz; ikisi de ana formdan gelir.
  const fields = new URLSearchParams(new FormData(mainForm));
  for (const [name, value] of new FormData(form)) fields.set(name, value);
  fields.set("question", question);

  const turn = turnTemplate.content.cloneNode(true).firstElementChild;
  turn.querySelector(".question").textContent = question;
  turns.append(turn);
  if (form === mainForm) box.value = "";
  else form.remove();
  turn.scrollIntoView({ block: "end" });

  const reply = turn.querySelector(".reply");
  document.body.dataset.waiting = "true";
  try {
    const response = await fetch("/ask", { method: "POST", body: fields });
    if (!response.headers.get("content-type")?.startsWith("text/html")) throw new Error();
    reply.innerHTML = await response.text();
  } catch {
    reply.innerHTML =
      '<div class="answer is-error"><p class="text">Cevap alınamadı. Yeniden sormayı dene.</p></div>';
  } finally {
    delete document.body.dataset.waiting;
  }
  turn.scrollIntoView({ block: "end" });
  (reply.querySelector("textarea") ?? mainForm.elements.question).focus();
});

// Yükleme uzun sürebilir; düğme bekletildiğini söyler ve ikinci kez basılamaz.
document.querySelector("form[data-busy]")?.addEventListener("submit", (event) => {
  const button = event.target.querySelector("button.main");
  button.disabled = true;
  button.textContent = event.target.dataset.busy;
});
