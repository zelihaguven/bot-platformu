// Sunucuda yazılan sayfaların (bot formu, paylaşma, marketplace) küçük işleri. Ana ekran ve
// sohbet frontend/ içindedir.

const side = document.querySelector("#side");
const person = document.querySelector("#user");
person?.addEventListener("change", (event) => event.target.form.submit());
// Geri dönünce tarayıcı son seçilen kişiyi geri koyar; sayfa ise öncekinindir.
addEventListener("pageshow", () => {
  if (person) person.value = document.body.dataset.user;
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
