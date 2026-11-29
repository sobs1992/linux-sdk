// bare-web: the device's pages (/usr/sbin/bare-web's API): one page per
// part, picked by the address' #part; uploads by XHR (its progress), jobs
// followed by server-sent events.
"use strict";

const $ = (sel, el) => (el || document).querySelector(sel);
const $$ = (sel, el) => Array.from((el || document).querySelectorAll(sel));

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}

// every request that changes anything says it comes from this page (the
// server refuses such requests of other sites' forms and images)
const FROM_PAGE = { "X-Requested-With": "bare-web" };

async function api(method, url, body) {
  const opt = { method, headers: Object.assign({}, FROM_PAGE) };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch(url, opt);
  } catch (e) {
    throw new Error("Приставка не отвечает. Проверьте кабель USB или Wi-Fi.");
  }
  // over Wi-Fi: the session of the PIN is over (a new PIN, 24 h, a restart):
  // the page asks for it again
  if (r.status === 401) location.reload();
  let j = null;
  try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error((j && j.error) || ("Ошибка " + r.status));
  return j;
}

function mb(bytes) {
  if (bytes === null || bytes === undefined) return "…";
  if (bytes >= 1 << 30) return (bytes / (1 << 30)).toFixed(1).replace(".", ",") + " ГБ";
  if (bytes >= 1 << 20) return Math.round(bytes / (1 << 20)) + " МБ";
  if (bytes >= 1 << 10) return Math.round(bytes / (1 << 10)) + " КБ";
  return bytes + " Б";
}

function mib(n) {
  return n >= 1024 ? (n / 1024).toFixed(1).replace(".", ",") + " ГБ" : n + " МБ";
}

function when(t) {
  if (!t) return "—";
  return new Date(t * 1000).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

function banner(text, bad) {
  const b = $("#banner");
  b.hidden = !text;
  b.textContent = text || "";
  b.classList.toggle("bad", !!bad);
}

function say(err) {
  banner(err.message || String(err), true);
}

// a window of the page over it (not window.confirm): its title, its text
// (nodes), its buttons [{label, value, cls, focus}]; the value of the button
// pressed, null for Esc, a click beside it or another page (the address
// changed: back, forward): no window stays over a page it was not asked on.
// The focus starts on the button with focus (the safe one: "Отмена").
function ask(title, body, buttons) {
  return new Promise(resolve => {
    const back = h("div", { class: "modal-back" });
    const was = document.activeElement;
    let open = true;
    const gone = () => { if (!asking) end(null); };	// (the question of a way off stays: moves change its target)
    const end = v => {
      if (!open) return;
      open = false;
      back.remove();
      document.removeEventListener("keydown", key, true);
      window.removeEventListener("hashchange", gone);
      if (was && was.focus) was.focus();
      resolve(v);
    };
    window.addEventListener("hashchange", gone);
    if (typeof W === "object" && W.result) { W.result = false; banner(""); }	// a save's result: not over a new question
    const btns = buttons.map(b => h("button", { class: b.cls || null, type: "button", onclick: () => end(b.value) }, b.label));
    const box = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-labelledby": "modal-title" },
      h("h2", { id: "modal-title" }, title), h("div", { class: "modal-body" }, body), h("div", { class: "actions" }, btns));
    const key = e => {
      if (e.key === "Escape") { e.preventDefault(); end(null); }
      else if (e.key === "Tab") {	// the focus stays in the window
        const i = btns.indexOf(document.activeElement);
        e.preventDefault();
        btns[(i + (e.shiftKey ? btns.length - 1 : 1)) % btns.length].focus();
      }
    };
    back.addEventListener("mousedown", e => { if (e.target === back) end(null); });
    back.append(box);
    document.body.append(back);
    document.addEventListener("keydown", key, true);
    (btns[buttons.findIndex(b => b.focus)] || btns[0]).focus();
  });
}

// A button whose action changes something on the device: its handler wrapped,
// so that while its request is on its way the button is off and a second click
// or Enter sends nothing; on again after the answer, whatever it was.
function guard(fn) {
  return async function (e) {
    const b = e && e.currentTarget && e.currentTarget.dataset ? e.currentTarget : null;
    if (b && b.dataset.busy) return;	// (not .disabled: the handler may turn buttons off itself)
    if (b) { b.dataset.busy = "1"; b.setAttribute("aria-disabled", "true"); }
    try { return await fn.call(this, e); } finally {
      if (b) { delete b.dataset.busy; b.removeAttribute("aria-disabled"); }
    }
  };
}

// ---- pages ------------------------------------------------------------------

const pages = {};
let timer = null;
let shownHash = null;
let carryBanner = null;	// the result of a save made on the way off a page: shown on the next one

// leaving a page that has unsaved edits (a game's recipe): asked first; false: stay
async function mayLeave() {
  return typeof gameMayLeave === "function" ? gameMayLeave() : true;
}

function gameOf(hash) { return (hash || "").split("/").slice(0, 2).join("/"); }

// The tab's history holds only the addresses shown, in their order. While the
// recipe of a game is shown its entry is the recipe's place. A way off it with
// unsaved changes asks once: moves meanwhile (back, forward, a menu item, an
// address typed) open no second question and close none; the answer is about
// the last one (where the address is when it is answered). «Остаться» (and a
// refused save) brings the address back to the recipe's place itself, however
// far the moves went: history.go(the recipe's place − the place now); its own
// way back is no way off. A move that dropped the recipe's entry (a new entry
// after going back) leaves its place to an address never shown: that entry
// becomes the recipe's again (replaceState). One way for every browser; the
// places come from the Navigation API where there is one (an entry's index,
// the recipe's entry found by its key: right also for an entry the browser
// replaced without a hashchange, and in a full history: Chrome keeps 50), else
// from the number each entry passed is given (history.state.i).
let lastSeen = 0;	// the place of the entry the address was last on (no Navigation API)
let recipeAt = null;	// the recipe shown: {hash, key (Navigation API), i}
let asking = false;	// the question of a way off is open: moves meanwhile change its target only
let returning = null;	// the address our own history.go() is bringing back
const NAV = !!(window.navigation && navigation.currentEntry);
function placeOfEntry() { const s = history.state; return s && typeof s.i === "number" ? s.i : null; }

// the place of the entry the address is on now (each entry passed is given its number)
function placeNow() {
  let i = placeOfEntry();
  if (i === null) {	// a new entry (pushed from the last one seen)
    i = lastSeen + 1;
    history.replaceState({ i }, "", location.href);
  }
  lastSeen = i;
  return NAV ? navigation.currentEntry.index : i;
}

// the recipe's place now (null: its entry is no more: the number it had)
function recipePlace() {
  if (NAV && recipeAt.key) {
    const k = navigation.entries().findIndex(e => e.key === recipeAt.key);
    if (k >= 0) return k;
    return navigation.currentEntry.index - (lastSeen - recipeAt.i);
  }
  return recipeAt.i;
}

// back on the recipe's place: the address the recipe's again (its entry, or the
// entry never shown that took its place)
function backToRecipe() {
  const steps = recipePlace() - placeNow();
  if (steps) {
    returning = recipeAt.hash;
    history.go(steps);
  } else if (gameOf(location.hash) !== gameOf(recipeAt.hash)) {
    history.replaceState({ i: lastSeen }, "", recipeAt.hash);
  }
}

placeNow();

async function show() {
  if (returning !== null) {	// our way back: on the recipe's place again
    const r = returning;
    returning = null;
    placeNow();
    if (gameOf(location.hash) !== gameOf(r)) history.replaceState({ i: lastSeen }, "", r);	// its entry no more: that place is the recipe's
    return;
  }
  if (asking) { placeNow(); return; }	// the question open: its target is wherever the address is
  // off the recipe of a game (another page, another game) with unsaved changes: asked first
  const prev = shownHash;
  if (prev !== null && prev.startsWith("#game/") && gameOf(location.hash) !== gameOf(prev)) {
    placeNow();
    asking = true;
    let go;
    try { go = await mayLeave(); } finally { asking = false; }
    if (!go) { backToRecipe(); return; }
    if (gameOf(location.hash) === gameOf(prev)) {	// back on the recipe meanwhile: nothing to leave
      if (W.r) renderTab();
      return;
    }
  }
  placeNow();
  shownHash = location.hash;
  recipeAt = shownHash.startsWith("#game/") ?
    { hash: shownHash, key: NAV ? navigation.currentEntry.key : null, i: lastSeen } : null;
  // #part, or #game/FOLDER: a game's page
  const [name, ...rest] = (location.hash || "#status").slice(1).split("/");
  const p = pages[name] ? name : "status";
  document.body.dataset.page = p;	// (the recipe's page: wider, its guide beside the editor)
  $$(".page").forEach(s => { s.hidden = s.id !== "page-" + p; });
  $$("nav a").forEach(a => {
    const on = a.getAttribute("href") === "#" + (p === "game" ? "workshop" : p);
    a.classList.toggle("on", on);
    const nav = a.parentElement;	// the phone's menu: one row that scrolls, its page in sight
    if (on && nav.scrollWidth > nav.clientWidth)
      nav.scrollLeft = a.getBoundingClientRect().left - nav.getBoundingClientRect().left + nav.scrollLeft -
        (nav.clientWidth - a.offsetWidth) / 2;
  });
  const same = p === "game" && prev !== null && gameOf(prev) === gameOf(location.hash);
  if (!same) {
    banner(carryBanner ? carryBanner.text : "", carryBanner && carryBanner.bad);
    carryBanner = null;
  }
  clearInterval(timer);
  timer = null;
  if (!same) stopCheck();
  pages[p](decodeURIComponent(rest.join("/")), same);
}

// ---- status -----------------------------------------------------------------

// a card of the status: its name, its value (one line), a line under it, a meter
// (sub: a line, or lines: each one line, none wraps)
function card(k, v, meter, sub) {
  return h("div", { class: "card" }, h("div", { class: "k" }, k), h("div", { class: "v", title: v }, v),
    (Array.isArray(sub) ? sub : [sub]).filter(x => x).map(x => h("div", { class: "sub", title: x }, x)),
    meter === undefined ? null : h("div", { class: "meter" }, h("i", { style: "width:" + meter + "%" })));
}

// [free, "of total", used %]
function room(r) {
  if (!r) return ["—", null, undefined];
  const used = r.total_mb ? Math.round((r.total_mb - r.free_mb) * 100 / r.total_mb) : 0;
  return [mib(r.free_mb) + " свободно", "из " + mib(r.total_mb), used];
}

const SINK = { speaker: "динамик", headphones: "наушники", bt: "Bluetooth" };
const AUDIO_OUT = { auto: "вывод звука: авто", speaker: "вывод звука: динамик", headphones: "вывод звука: наушники" };

// the sound: where it is heard now (while bare_app says it: a game or the
// stream runs), else the output chosen; the volumes of each sink below
function soundCard(a) {
  if (!a || (a.out === null && !a.now)) return card("Звук", "—", undefined, "bare_app не запущен");
  const levels = Object.entries(a.levels || {}).map(([k, v]) => SINK[k] + " " + v + " %").join(" · ");
  if (a.now && a.now.sink) {
    const v = a.now.volume === null || a.now.volume === undefined ? "" : ", " + a.now.volume + " %";
    return card("Звук сейчас", SINK[a.now.sink] + v, a.now.volume === null ? undefined : a.now.volume,
      AUDIO_OUT[a.out] || null);
  }
  return card("Звук", (AUDIO_OUT[a.out] || "—").replace("вывод звука: ", ""), undefined,
    levels ? "громкость: " + levels : null);
}

async function statusPage() {
  let failed = false;	// the banner is this page's "no answer": cleared once it answers (no other's)
  const tick = async () => {
    let s;
    try { s = await api("GET", "/api/status"); } catch (e) { failed = true; return say(e); }
    if (failed) banner("");
    failed = false;
    $("#unit").textContent = s.unit || "";
    const rel = s.release || {};
    const c = s.card || {};
    const [cardText, cardSub, cardUsed] = c.usb_disk ? ["у компьютера", "отдана как USB-диск", undefined] :
      c.mounted ? room(c.room) : ["не вставлена", null, undefined];
    const [dataText, dataSub, dataUsed] = room(s.data);
    const b = s.battery || {};
    const bat = b.capacity !== undefined ? b.capacity + " %" : "—";
    const batSub = b.status === "Charging" ? "заряжается" : b.status === "Full" ? "заряжена" :
      b.external ? "питание по кабелю" : b.status === "Discharging" ? "от батареи" : null;
    const ab = s.ab || {};
    const run = s.running;
    let now = run ? run.name : s.bare_app ? "игра не запущена" : "—";
    let nowSub = run ? [run.minimized ? "свёрнута" : "идёт", run.fps !== null && run.fps !== undefined ?
      String(run.fps).replace(".", ",") + " кадр/с" : null].filter(x => x).join(", ") :
      s.bare_app ? "главный экран" : "bare_app не запущен";
    if (s.job && !s.job.ended)
      nowSub = ({ update: "идёт обновление ", delete: "идёт удаление " }[s.job.kind] || "идёт установка ") + s.job.title;
    $("#status-body").replaceChildren(
      card("Сейчас", now, undefined, nowSub),
      card("Батарея", bat, b.capacity, batSub),
      soundCard(s.audio),
      card("Карта игр", cardText, cardUsed, cardSub),
      card("Память приставки (/data)", dataText, dataUsed, dataSub),
      // the build number first (BUILD=; a system older than build numbers: its day)
      card("Система", rel.BUILD ? "сборка " + rel.BUILD : (rel.BUILT || "?"), undefined,
        [rel.BUILD ? rel.BUILT : null, "SDK " + (rel.SDK || "?"), rel.BARE_APP ? "bare_app " + rel.BARE_APP : null]),
      // the two copies of the system (the guide's «Обновление системы»: the one that runs and the spare one)
      card("Работает копия системы", ab.running ? ab.running.toUpperCase() : "—", undefined,
        ab.running ? "вторая — запасная" : null),
      card("Приставка", s.unit || "ogu"));
    const rec = s.recent || [];
    $("#status-recent").replaceChildren(rec.length ? h("ul", { class: "recent" }, rec.map(g => h("li", null,
      g.there ? h("a", { href: "#game/" + encodeURIComponent(g.id) }, g.name) : h("span", null, g.name),
      h("span", { class: "small" }, when(g.time))))) : h("p", { class: "small" }, "Игры ещё не запускались."));
  };
  await tick();
  timer = setInterval(tick, 5000);
}
pages.status = statusPage;

// ---- uploads ----------------------------------------------------------------

const queue = [];
let upNow = null;	// the upload on its way
let uploading = false;

function setupDrops() {
  for (const d of $$(".drop")) {
    const place = d.dataset.place;
    const input = $("input[type=file]", d);
    input.addEventListener("change", () => { addFiles(place, input.files); input.value = ""; });
    d.addEventListener("dragover", e => { e.preventDefault(); d.classList.add("over"); });
    d.addEventListener("dragleave", () => d.classList.remove("over"));
    d.addEventListener("drop", e => {
      e.preventDefault();
      d.classList.remove("over");
      // a folder is not uploaded (the device takes files by their own name)
      const got = [];
      let folders = 0;
      for (const i of Array.from(e.dataTransfer.items || [])) {
        if (i.kind !== "file") continue;
        const en = i.webkitGetAsEntry ? i.webkitGetAsEntry() : null;
        if (en && en.isDirectory) { folders++; continue; }
        const f = i.getAsFile();
        if (f) got.push(f);
      }
      if (!e.dataTransfer.items) got.push(...Array.from(e.dataTransfer.files));
      if (folders)
        banner("Папки целиком отсюда не загружаются: перетащите файлы из папки или скопируйте " +
          "папку через «USB-диск» на приставке.", true);
      addFiles(place, got);
    });
  }
}

// UPLOAD-KIND-BEGIN (scripts/test-bare-web.py runs this part in node)
// Where a file put into the install page's one field goes: {place: "install"
// | "redist"}, {refuse: why, link}, or {ask: why, choices} (the page asks:
// never a guess). name: the file's; batch: the names dropped with it; needs:
// the files the games in the install folder lack (game-install scan's "need":
// a name, "*" any text); there: the names in the install folder now.
//   kind of file                       | with it (batch or install folder) | goes
//   .upd / saves-*.zip / recipe-*.zip  | -                                 | refused, where it belongs said
//   a name of "Не хватает файлов"       | -                                 | redist
//   directx*redist*.exe                | -                                 | redist (game-install opens it there)
//   setup_*.exe (GOG's installers)     | -                                 | install
//   NAME.exe                           | NAME-N.bin                        | install
//   NAME.exe                           | none of its .bin                  | asked: install / redist
//   NAME-N.bin                         | NAME.exe                          | install
//   .bin                               | no .exe it is part of             | asked: install / redist
//   .dll .cab .ttf .ttc .otf .fon .ax .ocx | -                             | redist (install takes .exe and folders only)
//   an archive, anything else          | -                                 | asked: redist / not uploaded
const REDIST_EXT = /\.(dll|cab|ttf|ttc|otf|fon|ax|ocx)$/i;
function globRe(p) {
  return new RegExp("^" + p.toLowerCase().replace(/[.+^${}()|[\]\\?]/g, "\\$&").replace(/\*/g, ".*") + "$");
}
function uploadKind(name, batch, needs, there) {
  const low = name.toLowerCase();
  const near = (batch || []).concat(there || []).map(b => b.toLowerCase());
  if (/\.upd$/.test(low))
    return { refuse: "Это файл обновления системы: его загружают на странице «Обновление системы».", link: "#update" };
  if (/^saves-.+\.zip$/.test(low))
    return { refuse: "Это копия сохранений: её загружают на странице «Сохранения».", link: "#saves" };
  if (/^recipe-.+\.zip$/.test(low))
    return { refuse: "Это рецепт, выгруженный из Мастерской: на приставку его не загружают, его разбирает " +
      "scripts/recipe-import.py на компьютере в каталоге SDK." };
  if ((needs || []).some(n => globRe(n.split("/").pop()).test(low))) return { place: "redist" };
  if (/directx.*redist.*\.exe$/.test(low)) return { place: "redist" };
  const which = "Это установщик игры (в install) или файл, который просит рецепт игры (в redist)?";
  if (/\.bin$/.test(low)) {
    const m = /^(.*)-\d+\.bin$/.exec(low);
    if (m && near.includes(m[1] + ".exe")) return { place: "install" };
    return { ask: "Рядом нет установщика (.exe), частью которого был бы этот файл. " + which,
      choices: ["install", "redist"] };
  }
  if (/\.exe$/.test(low)) {
    const stem = low.slice(0, -4);
    if (/^setup_/.test(low) || near.some(b => b.startsWith(stem + "-") && /-\d+\.bin$/.test(b)))
      return { place: "install" };
    return { ask: "Это установщик игры или программа-установщик для Windows (например, библиотек)? " +
      "Установщики игр кладутся в install, остальное — в redist.", choices: ["install", "redist"] };
  }
  if (REDIST_EXT.test(low)) return { place: "redist" };
  if (/\.(zip|7z|rar|tar|gz|tgz|xz|iso)$/.test(low))
    return { ask: "Приставка не распаковывает архивы игр: игру распакуйте на компьютере и скопируйте папку через " +
      "«USB-диск». Если это файл, который просит рецепт игры (мод, перевод), его место — redist.", choices: ["redist"] };
  return { ask: "Приставка не знает, что это за файл. Если его просит рецепт игры (список «Не хватает файлов»), " +
    "его место — redist.", choices: ["redist"] };
}
// UPLOAD-KIND-END

// the files the games in the install folder lack (the last scan's "need")
let installNeeds = [], installThere = [];
const PLACE_WORDS = { install: "Установщик игры (в install)", redist: "Файл для игр (в redist)" };

function addFiles(place, list) {
  const box = $(".uploads[data-place=" + place + "]");
  const batch = Array.from(list).map(f => f.name);
  const add = (f, to, row) => {
    // the same file to the same place again while it waits or goes: not twice
    if (queue.concat(upNow ? [upNow] : []).some(q => q.place === to && q.file.name === f.name)) {
      if (row) row.remove();
      banner("Файл " + f.name + " уже в очереди загрузки.", true);
      return;
    }
    const bar = h("div", { class: "meter" }, h("i", { style: "width:0%" }));
    const state = h("span", { class: "state" }, "ждёт");
    const r = h("div", { class: "up" }, h("div", { class: "name" }, h("span", null, f.name + " (" + mb(f.size) + ")" +
      (place === "auto" ? " → " + to : "")), state), bar);
    if (row) row.replaceWith(r); else box.append(r);
    queue.push({ place: to, box: place, file: f, row: r, bar, state });
  };
  for (const f of list) {
    if (place === "saves" && !/^saves-.+\.zip$/i.test(f.name)) {
      banner("Это не копия сохранений (saves-….zip): " + f.name, true);
      continue;
    }
    if (place === "updates" && !f.name.toLowerCase().endsWith(".upd")) {
      banner("Это не файл обновления (.upd): " + f.name, true);
      continue;
    }
    if (place !== "auto") { add(f, place); continue; }
    const k = uploadKind(f.name, batch, installNeeds, installThere);
    if (k.place) { add(f, k.place); continue; }
    if (k.refuse) {
      box.append(h("div", { class: "up bad" }, h("div", { class: "name" }, h("span", null, f.name),
        h("span", { class: "state" }, "не загружен")), h("div", { class: "small" }, k.refuse + " ",
        k.link ? h("a", { href: k.link }, "Перейти") : null)));
      continue;
    }
    // not sure: the page asks (the file waits; the others go meanwhile)
    const row = h("div", { class: "up ask" }, h("div", { class: "name" }, h("span", null, f.name + " (" + mb(f.size) + ")"),
      h("span", { class: "state" }, "куда положить?")), h("div", { class: "small" }, k.ask));
    row.append(h("div", { class: "actions" }, k.choices.map(c => h("button", { class: "secondary", type: "button",
      onclick: () => { add(f, c, row); pump(); } }, PLACE_WORDS[c])),
    h("button", { class: "secondary", type: "button", onclick: () => row.remove() }, "Не загружать")));
    box.append(row);
  }
  pump();
}

// one file at a time: the card writes faster so
function pump() {
  if (uploading || !queue.length) return;
  uploading = true;
  const u = queue.shift();
  upNow = u;
  const x = new XMLHttpRequest();
  const t0 = Date.now();
  x.open("PUT", (u.place === "saves" ? "/api/saves/upload/" : "/api/upload/" + u.place + "/") +
    encodeURIComponent(u.file.name));
  x.setRequestHeader("X-Requested-With", FROM_PAGE["X-Requested-With"]);
  x.upload.onprogress = e => {
    if (!e.lengthComputable) return;
    const p = Math.floor(e.loaded * 100 / e.total);
    const s = (Date.now() - t0) / 1000;
    $("i", u.bar).style.width = p + "%";
    u.state.textContent = p + " %" + (s > 1 ? ", " + (e.loaded / s / 1e6).toFixed(1).replace(".", ",") + " МБ/с" : "");
  };
  const end = (ok, text) => {
    u.row.classList.add(ok ? "ok" : "bad");
    u.state.textContent = text;
    if (ok) $("i", u.bar).style.width = "100%";
    uploading = false;
    upNow = null;
    if (!queue.length) uploaded(u.place);
    pump();
  };
  x.onload = () => {
    let j = null;
    try { j = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
    if (x.status === 200) {
      const s = j && j.seconds ? j.seconds : (Date.now() - t0) / 1000;
      end(true, "записан, " + (u.file.size / Math.max(s, 0.001) / 1e6).toFixed(1).replace(".", ",") + " МБ/с");
    } else {
      end(false, (j && j.error) || ("ошибка " + x.status));
    }
  };
  x.onerror = () => end(false, "оборвалось: приставка не отвечает (кабель?)");
  x.send(u.file);
}

function uploaded(place) {
  if (place === "install" || place === "redist") scanInstall();
  if (place === "updates") updateFiles();
  if (place === "saves") savesPage();
}

// ---- jobs -------------------------------------------------------------------

function follow(job, box, onEnd) {
  box.hidden = false;
  box.className = "job";
  const head = h("div", null, ({ update: "Обновление ", delete: "Удаление " }[job.kind] || "Установка ") + job.title);
  const bar = h("div", { class: "meter" }, h("i", { style: "width:0%" }));
  const text = h("div", { class: "text" }, "начинаю…");
  const skips = h("div", { class: "skips" });
  box.replaceChildren(head, bar, text, skips);
  let step = { n: 0, m: 1, text: "" };
  const src = new EventSource("/api/job/" + job.id + "/events");
  const skipped = [];
  src.onmessage = m => {
    const e = JSON.parse(m.data);
    if (e.type === "step") {
      step = e;
      text.textContent = "Шаг " + e.n + " из " + e.m + ": " + e.text;
      $("i", bar).style.width = Math.round((e.n - 1) * 100 / e.m) + "%";
    } else if (e.type === "progress") {
      text.textContent = "Шаг " + step.n + " из " + step.m + ": " + step.text + ", " + e.percent + " %";
      $("i", bar).style.width = Math.round(((step.n - 1) + e.percent / 100) * 100 / step.m) + "%";
    } else if (e.type === "skip") {
      if (e.what === "file") skipped.push(e.arg);
      else if (e.what === "prepare") skips.textContent = "Подготовка игры для приставки прошла не до конца: " +
        "игра может работать не так, как задумано.";
      if (skipped.length) skips.textContent = "Не хватает файлов: " + skipped.join(", ") +
        ". Без них игра может не запуститься: положите их в папку redist (ниже) и установите игру снова.";
    } else if (e.type === "done" || e.type === "fail") {
      src.close();
      box.classList.add(e.type);
      text.textContent = e.text;
      if (e.type === "done") $("i", bar).style.width = "100%";
      if (onEnd) onEnd(e);
    }
  };
  src.onerror = () => {
    if (src.readyState === EventSource.CLOSED) text.textContent = "Связь с приставкой потеряна.";
  };
}

async function resume(kind, box, onEnd) {
  try {
    const j = (await api("GET", "/api/job")).job;
    if (j && j.kind === kind && (!j.ended || Date.now() / 1000 - j.started < 3600)) follow(j, box, onEnd);
  } catch (e) { /* shown elsewhere */ }
}

// ---- install ----------------------------------------------------------------

const STATE = { new: ["новая", "new"], installed: ["уже установлена", "installed"],
  unknown: ["приставка не знает эту игру", "unknown"],
  installer: ["этот установщик приставка не распаковывает", "installer"] };

function entryBox(e) {
  const [stateText, stateClass] = STATE[e.state] || [e.state, ""];
  const meta = [e.kind === "installer" ? "установщик" : "папка", e.name];
  if (e.size_mb) meta.push("нужно " + mib(e.size_mb) + " места");
  const box = h("div", { class: "entry" },
    h("div", { class: "title" }, e.title, " ", h("span", { class: "tag " + stateClass }, stateText)),
    h("div", { class: "meta" }, meta.join(" · ")));
  if (e.need.length)
    box.append(h("div", { class: "need" }, "Не хватает файлов: " + e.need.join(", ") +
      ". Без них игра может не запуститься. Положите их в папку redist (ниже на этой странице)."));
  let exe = null;
  let title = null;
  if (e.state === "unknown") {
    if (e.exe.length) {
      exe = h("select", null, e.exe.map(x => h("option", { value: x }, x)));
      title = h("input", { type: "text", value: e.title });
      box.append(h("div", { class: "pick" }, h("label", null, "Программа, которая запускает игру:"), exe,
        h("label", null, "Название на главном экране:"), title));
    } else {
      box.append(h("div", { class: "need" }, "В ней не найдено программ Windows (.exe)."));
    }
  }
  const go = h("button", { disabled: e.state === "installer" || (e.state === "unknown" && !exe) },
    e.state === "installed" ? "Установить заново" : "Установить");
  go.onclick = guard(async () => {
    const body = { path: e.path, replace: e.state === "installed", title: e.title };
    if (e.state === "installed" && !confirm("«" + e.title + "» уже есть на карте. Заменить её этой " +
        "копией? Сохранения игры останутся.")) return;
    if (e.kind === "installer" && !confirm("Установить «" + e.title + "» из установщика? Приставка " +
        "распакует его на карту" + (e.size_mb ? " (нужно " + mib(e.size_mb) + " свободного места)" : "") +
        " и настроит игру. Потом файлы установщика удалятся с карты, на компьютере они останутся.")) return;
    if (exe) { body.exe = exe.value; body.title = title.value; }
    try {
      const r = await api("POST", "/api/install/run", body);
      follow({ id: r.job, kind: "install", title: e.title }, $("#install-job"), () => scanInstall());
      $$("#install-list button").forEach(b => { b.disabled = true; });
    } catch (err) { say(err); }
  });
  const del = h("button", { class: "danger" }, "Удалить из папки install");
  del.onclick = guard(async () => {
    if (!confirm("Удалить «" + e.name + "» из папки install на карте игр? Установленные игры это не затронет.")) return;
    try {
      const r = await api("POST", "/api/install/remove", { path: e.path });
      banner(r.text);
      scanInstall();
    } catch (err) { say(err); }
  });
  box.append(h("div", { class: "actions" }, go, del));
  return box;
}

let scanning = null;

async function scanInstall() {
  if (scanning) return scanning;
  const list = $("#install-list");
  list.replaceChildren(h("p", { class: "small" }, "Смотрю, что лежит в папке install…"));
  scanning = (async () => {
    try {
      const r = await api("GET", "/api/install/scan");
      const running = (await api("GET", "/api/job")).job;
      list.replaceChildren();
      if (r.problem) { banner(r.problem, true); return; }
      if (!r.ok && r.error) banner(r.error, true);
      installNeeds = r.entries.flatMap(e => e.need || []);
      if (!r.entries.length) list.append(h("p", { class: "small" }, "Пусто. Перетащите установщик игры выше."));
      for (const e of r.entries) list.append(entryBox(e));
      if (running && !running.ended) $$("#install-list button").forEach(b => { b.disabled = true; });
      $("#redist-list").textContent = r.redist && r.redist.length ? "В папке redist: " + r.redist.join(", ") : "";
      const inInstall = (await api("GET", "/api/files/install")).files;
      installThere = inInstall.filter(f => !f.part).map(f => f.name);
      const parts = inInstall.filter(f => f.part);
      $("#install-parts").replaceChildren(...parts.map(f => {
        const b = h("button", { class: "danger" }, "Удалить недогруженный файл");
        b.onclick = guard(async () => {
          try { await api("DELETE", "/api/files/install/" + encodeURIComponent(f.name)); scanInstall(); } catch (err) { say(err); }
        });
        return h("div", { class: "entry" }, h("div", { class: "meta" }, "Недогруженный файл " + f.name +
          " (" + mb(f.size) + "): загрузка оборвалась. Загрузите файл снова или удалите его."), b);
      }));
    } catch (e) {
      list.replaceChildren();
      say(e);
    } finally {
      scanning = null;
    }
  })();
  return scanning;
}

pages.install = () => {
  scanInstall();
  resume("install", $("#install-job"), () => scanInstall());
};

// ---- games and logs ---------------------------------------------------------

// the log open on the games' page: {id, n} (one at a time, under its game's row);
// its view moves into the table (out of the document while the table is made anew)
let logOpen = null;
const logView = document.getElementById("log-view");

function closeLog() {
  const v = logView;
  logOpen = null;
  v.hidden = true;
  const row = v.closest("tr.logrow");
  $("#page-games").append(v);	// out of the table: its row goes
  if (row) row.remove();
  $$("#games-list button.log").forEach(b => b.classList.remove("on"));
}

// the log view right under the row of its game (rows made anew keep it)
function placeLog() {
  const v = logView;
  if (!logOpen) return;
  const tr = $$("#games-list tr[data-id]").find(r => r.dataset.id === logOpen.id);
  if (!tr) return closeLog();
  let row = v.closest("tr.logrow");
  if (!row || row.previousElementSibling !== tr) {
    if (row) row.remove();
    row = h("tr", { class: "logrow" }, h("td", { colspan: "4" }));
    tr.after(row);
    row.firstChild.append(v);
  }
  $$("#games-list button.log").forEach(b => b.classList.toggle("on", b.dataset.id === logOpen.id && +b.dataset.n === logOpen.n));
}

// a log button: opens its log under its game (another one closes), pressed
// again closes it
async function openLog(g, n) {
  if (logOpen && logOpen.id === g.id && logOpen.n === n) return closeLog();
  const v = logView;
  try {
    const r = await fetch("/api/logs/" + encodeURIComponent(g.id) + "/" + n);
    if (!r.ok) throw new Error("Журнала нет.");
    $("#log-text").textContent = await r.text();
  } catch (e) { return say(e); }
  $("#log-title").textContent = g.name + ": журнал " + n + (n === 1 ? " (последний запуск)" : "");
  $("#log-download").href = "/api/logs/" + encodeURIComponent(g.id) + "/" + n + "?download=1";
  logOpen = { id: g.id, n };
  showHeal(g, n);
  v.hidden = false;
  placeLog();
  const top = v.closest("tr").previousElementSibling.getBoundingClientRect().top;
  if (top < 0 || top > innerHeight * 0.6) v.closest("tr").previousElementSibling.scrollIntoView({ behavior: "smooth" });
}

// what the device can fix of a Windows game's last launch (stage 8): a library
// from the redist folder, a path of the game made writable; then a new launch
async function showHeal(g, n) {
  const box = $("#log-heal");
  box.hidden = true;
  box.replaceChildren();
  if (n !== 1 || g.kind !== "wine.ini" || !g.folder) return;
  let r;
  try { r = await api("GET", "/api/heal/" + encodeURIComponent(g.folder)); } catch (e) { return; }
  if (!r.suggestions.length) return;
  const note = h("div", { class: "small" });
  const run = h("button", { class: "secondary", hidden: true }, "Запустить игру ещё раз");
  run.onclick = guard(async () => {
    try { await api("POST", "/api/game/" + encodeURIComponent(g.folder) + "/launch"); note.textContent = "Игра запускается на приставке."; }
    catch (e) { say(e); }
  });
  const buttons = r.suggestions.map(sg => {
    const b = h("button", null, "Исправить: " + sg.text);
    b.title = sg.line;
    b.onclick = async () => {
      b.disabled = true;
      note.textContent = "Исправляю…";
      try {
        const x = await api("POST", "/api/heal/" + encodeURIComponent(g.folder), { kind: sg.kind, arg: sg.arg });
        note.textContent = x.text;
        run.hidden = false;
      } catch (e) { note.textContent = ""; b.disabled = false; say(e); }
    };
    return b;
  });
  box.replaceChildren(h("p", null, "В журнале найдена ошибка, которую приставка может исправить сама:"),
    h("div", { class: "actions" }, ...buttons, run), note);
  box.hidden = false;
}

// a file of the device downloaded by the browser (the server says its name)
function download(url) {
  const a = h("a", { href: url + (url.includes("?") ? "&" : "?") + "download=1", download: "" });
  document.body.append(a);
  a.click();
  a.remove();
}

async function makeReport(game, note) {
  note.textContent = "Собираю отчёт…";
  try {
    const r = await api("POST", "/api/report", game ? { game } : {});
    download("/api/reports/" + r.where + "/" + encodeURIComponent(r.name));
    note.textContent = "Готово: " + r.name + " (он же лежит " +
      (r.where === "card" ? "на карте игр в папке reports" : "в памяти приставки, /data/reports") + ").";
  } catch (e) {
    note.textContent = "";
    say(e);
  }
}

// The table of games made anew (its sizes are worked out meanwhile: again every
// 2 s): the same games in the same order, only the cells that changed are
// replaced, so that the log open under its row (its scroll, the text selected
// in it, the focus) is never moved; else the table whole.
function refreshGames(list, rows) {
  const old = list.querySelector("table.games");
  const now = old ? $$("tr[data-id]", old) : [];
  if (old && now.length === rows.length && now.every((r, i) => r.dataset.id === rows[i].dataset.id)) {
    rows.forEach((r, i) => {
      if (logOpen)	// the button of the log open as it is (placeLog()): not a change
        $$("button.log", r).forEach(b => b.classList.toggle("on", b.dataset.id === logOpen.id && +b.dataset.n === logOpen.n));
      const cells = Array.from(r.children), was = Array.from(now[i].children);
      cells.forEach((c, k) => {
        if (!was[k]) now[i].append(c);
        else if (was[k].outerHTML !== c.outerHTML) was[k].replaceWith(c);
      });
    });
    return;
  }
  list.replaceChildren(h("table", { class: "resp games" }, h("tr", null, h("th", null, "Игра"), h("th", null, "Размер"),
    h("th", null, "Последний запуск"), h("th", null, "Журналы и действия")), rows));
}

async function gamesPage() {
  const list = $("#games-list");
  let tries = 0;
  const load = async () => {
    let r;
    try { r = await api("GET", "/api/games"); } catch (e) { return say(e); }
    if (r.problem) banner(r.problem, true);
    const rows = r.games.map(g => {
      const logs = g.logs.map(l => h("button", { class: "secondary log", "data-id": g.id, "data-n": String(l.n),
        onclick: () => openLog(g, l.n) }, "Журнал " + l.n));
      const note = h("div", { class: "small" });
      const rep = h("button", { class: "secondary", onclick: guard(() => makeReport(g.id, note)) }, "Отчёт");
      // a game of its own folder on the card (not a built-in one): deleted as on the device
      const del = g.folder && g.kind !== "built-in" ?
        h("button", { class: "danger", onclick: guard(() => deleteGame(g, load)) }, "Удалить игру") : null;
      return h("tr", { "data-id": g.id }, h("td", { "data-label": "Игра" }, h("b", { class: "name" }, g.name),
        h("div", { class: "small" }, g.folder ? "/games/" + g.folder : "")),
        h("td", { "data-label": "Размер" }, g.folder ? mb(g.size) : "—"),
        h("td", { "data-label": "Последний запуск" }, when(g.last)),
        h("td", { class: "acts" }, h("div", { class: "logs" },
          logs.length ? logs : h("span", { class: "small none" }, "не запускалась"), rep),
        del ? h("div", { class: "del" }, del) : null, note));
    });
    refreshGames(list, rows);
    placeLog();
    // the sizes are worked out on the device meanwhile
    if (r.games.some(g => g.folder && g.size === null) && ++tries < 30 && location.hash === "#games")
      setTimeout(load, 2000);
  };
  closeLog();
  $("#games-job").hidden = true;
  list.replaceChildren(h("p", { class: "small" }, "Загружаю…"));
  load();
  resume("delete", $("#games-job"), () => load());
}
pages.games = gamesPage;

// a game deleted from the card: the device's words (i18n S_OPT_DEL_GAME_ASK_FMT),
// then a job of the device (big folders on exFAT take tens of seconds)
async function deleteGame(g, reload) {
  const size = g.size === null || g.size === undefined ? "размер ещё считается" : mb(g.size);
  if (!confirm("Удалить игру «" + g.name + "» с карты игр (/games/" + g.folder + ", " + size + ")? " +
    "Сохранения останутся в памяти приставки и вернутся, если поставить игру снова. " +
    "Правки Мастерской останутся в /games/recipes.")) return;
  try {
    const r = await api("POST", "/api/game/" + encodeURIComponent(g.folder) + "/delete");
    follow({ id: r.job, kind: "delete", title: g.name }, $("#games-job"), () => reload());
  } catch (e) { say(e); }
}

// ---- the workshop: the games' recipes (#workshop) ---------------------------

// 1 ключ, 2 ключа, 5 ключей
function keysWord(n) {
  const t = n % 10, hh = n % 100;
  return n + (t === 1 && hh !== 11 ? " ключ" : t >= 2 && t <= 4 && (hh < 12 || hh > 14) ? " ключа" : " ключей");
}

const RECIPE_KIND = { "wine.ini": "Windows", "game.ini": "своя программа", "built-in": "встроенная" };

async function workshopPage() {
  const list = $("#workshop-list"), search = $("#workshop-search");
  let games = [];
  const fill = () => {
    const q = search.value.trim().toLowerCase();
    const shown = games.filter(g => !q || g.name.toLowerCase().includes(q) || (g.folder || g.id).toLowerCase().includes(q));
    const rows = shown.map(g => {
      const go = () => { location.hash = "#game/" + encodeURIComponent(g.id); };
      const edits = g.kind === "built-in" ? "—" : g.layer_keys === null ? "не читаются" :
        g.layer_keys ? "есть, " + keysWord(g.layer_keys) : "нет";
      return h("tr", { class: "link", onclick: go },
        h("td", null, h("a", { href: "#game/" + encodeURIComponent(g.id) }, g.name),
          h("div", { class: "small" }, g.folder ? "/games/" + g.folder : "")),
        h("td", { "data-label": "Рецепт" }, RECIPE_KIND[g.kind] || g.kind), h("td", { "data-label": "Правки" }, edits),
        h("td", { "data-label": "Последний запуск" }, when(g.last)),
        h("td", null, g.running ? h("span", { class: "tag new" }, "идёт сейчас") : ""));
    });
    list.replaceChildren(shown.length ? h("table", { class: "resp" }, h("tr", null, h("th", null, "Игра"), h("th", null, "Рецепт"),
      h("th", null, "Правки"), h("th", null, "Последний запуск"), h("th", null, "")), rows) :
      h("p", { class: "small" }, games.length ? "Ничего не нашлось." : "Игр нет."));
  };
  search.oninput = fill;
  list.replaceChildren(h("p", { class: "small" }, "Загружаю…"));
  try {
    const r = await api("GET", "/api/games");
    if (r.problem) banner(r.problem, true);
    games = r.games;
  } catch (e) { return say(e); }
  fill();
}
pages.workshop = workshopPage;

// ---- the workshop: a game's recipe and the check of it (#game/FOLDER) ----------

// A recipe is edited as its text only (the «Рецепт» tab: wine.ini or game.ini),
// with the guide «Как редактировать рецепт» beside it. W.r: the recipe as the
// device has it (GET /api/recipe); W.text: the text in the editor (null: as
// saved, W.r.text); W.textErrors: the lines the server refused [{line, text,
// key}]; W.pick: the key the help shows while the cursor is not on it (picked
// in the guide, in "Мои правки" or by an error) {sec, key}, null: the cursor's.
const W = { folder: null, r: null, schema: null, tab: "recipe", text: null, stop: [] };
const TABS = { recipe: "Рецепт", check: "Проверка", export: "Экспорт" };

function shown(v) {
  if (v === undefined || v === null) return "—";
  return Array.isArray(v) ? (v.length ? v.join("; ") : "(пусто)") : (v === "" ? "(пусто)" : v);
}

// RECIPE-TEXT-BEGIN (scripts/test-bare-web.py runs this part in node)
// The recipe's text line by line as bare_app's ini.c reads it (blanks " \t\r\v\f"
// only; ";" or "#" first: a comment; "[name]": a section; "key = value"): where
// each key is, for the editor and its guide. The page never makes the layer of
// a text: the server does (PUT /api/recipe/F/text), by the same rules.
const CBLANK = " \t\r\v\f";
function ctrim(s) {
  let a = 0, b = s.length;
  while (a < b && CBLANK.includes(s[a])) a++;
  while (b > a && CBLANK.includes(s[b - 1])) b--;
  return s.slice(a, b);
}

// each line {n (from 1), start, end (offsets of the text), kind (blank, comment,
// section, key, bad), sec (the section it is in, lower case), name (of the
// section or the key, as written), key (lower case), value (its comment cut)}
function textLines(text) {
  const out = [];
  let sec = "", start = 0, n = 0;
  for (const raw of text.split("\n")) {
    const t = ctrim(raw);
    const l = { n: ++n, start, end: start + raw.length, sec, kind: "bad" };
    if (!t || t[0] === ";" || t[0] === "#") l.kind = t ? "comment" : "blank";
    else if (t[0] === "[") {
      const e = t.indexOf("]");
      l.kind = "section";
      l.name = ctrim(e >= 0 ? t.slice(1, e) : t.slice(1));
      sec = l.sec = l.name.toLowerCase();
    } else {
      const i = t.indexOf("=");
      if (i > 0 && ctrim(t.slice(0, i))) {
        l.kind = "key";
        l.name = ctrim(t.slice(0, i));
        l.key = l.name.toLowerCase();
        l.value = ctrim(t.slice(i + 1).replace(/[ \t\r\v\f][;#].*$/, "").replace(/^[;#].*$/, ""));
      }
    }
    out.push(l);
    start += raw.length + 1;
  }
  return out;
}

// the line of an offset (the cursor)
function lineOf(lines, pos) {
  for (const l of lines) if (pos <= l.end) return l;
  return lines[lines.length - 1];
}

// the lines of a key (a list's: each of them)
function keyLines(lines, sec, key) {
  return lines.filter(l => l.kind === "key" && l.sec === sec.toLowerCase() && l.key === key.toLowerCase());
}

// key = value put into the text: a key the text has given that value on its
// line (add: one more line, a list's next value), else a new line in its
// section (after the section's last key line, the top: before the first
// section), the section made at the end where the text has none. {text, n
// (the line's number), from, to (the value in the new text)}
function keyPut(text, sec, key, value, add) {
  const lines = textLines(text);
  const line = key + " = " + value;
  const mine = keyLines(lines, sec, key);
  const done = (t, start) => ({ text: t, n: t.slice(0, start).split("\n").length,
    from: start + key.length + 3, to: start + key.length + 3 + value.length });
  if (mine.length && !add) {
    const l = mine[0];
    return done(text.slice(0, l.start) + line + text.slice(l.end), l.start);
  }
  const s = sec.toLowerCase();
  let after = null;	// the line after which it goes
  if (mine.length) after = mine[mine.length - 1];
  else if (!s) {
    const head = lines.findIndex(l => l.kind === "section");
    const top = head < 0 ? lines : lines.slice(0, head);
    const keys = top.filter(l => l.kind === "key");
    after = keys.length ? keys[keys.length - 1] : null;
    if (!after) {	// no key at the top: before the first section, after what is above it
      const above = top.filter(l => l.kind !== "blank");
      after = above.length ? above[above.length - 1] : null;
      if (!after) return done(line + "\n" + text, 0);
    }
  } else {
    const heads = lines.filter(l => l.kind === "section" && l.sec === s);
    if (heads.length) {
      const h0 = heads[heads.length - 1];
      const next = lines.find(l => l.n > h0.n && l.kind === "section");
      const block = lines.filter(l => l.n > h0.n && (!next || l.n < next.n) && l.kind === "key");
      after = block.length ? block[block.length - 1] : h0;
    } else {	// a new section at the end, a blank line before it
      const pre = text === "" ? "" : text.endsWith("\n\n") ? "" : text.endsWith("\n") ? "\n" : "\n\n";
      const head = "[" + s + "]\n";
      return done(text + pre + head + line + "\n", text.length + pre.length + head.length);
    }
  }
  return done(text.slice(0, after.end) + "\n" + line + text.slice(after.end), after.end + 1);
}

// the one change of the editor's text from old to new (an edit the browser can undo)
function diffEdit(a, b) {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  let j = 0;
  while (j < a.length - i && j < b.length - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++;
  return { from: i, to: a.length - j, insert: b.slice(i, b.length - j) };
}

// The keys whose one line is a set of "name=value" pairs (by the kind of recipe):
// how the readers split them (bare_app_wine: env by blanks; the SDL driver:
// keys and gamepad by commas), whether names are told by case (a variable's).
const PAIR_SETS = {
  wine: { env: { split: /[ \t]+/, join: " ", cased: true } },
  native: { keys: { split: /[ \t]*,[ \t]*/, join: ", " }, gamepad: { split: /[ \t]*,[ \t]*/, join: ", " } },
};

// a guide's change of the text: the key given value, by what the key is: a set of
// pairs (keys, gamepad, env): the pairs named replaced or added, the others kept; a
// list (add): one more line, never a value it has already (null: nothing to do);
// else the key's line (or a new one). {text, n, from, to} as keyPut()
function guidePut(text, kind, sec, key, value, add) {
  const set = !sec && (PAIR_SETS[kind] || {})[key.toLowerCase()];
  if (set) {
    const l = keyLines(textLines(text), "", key)[0];
    const name = p => { const n = p.split("=")[0].trim(); return set.cased ? n : n.toLowerCase(); };
    const want = value.split(set.split).filter(x => x);
    const names = want.map(name);
    const cur = l ? l.value.split(set.split).filter(x => x) : [];
    const kept = cur.map(p => names.includes(name(p)) ? want[names.indexOf(name(p))] : p);
    const out = kept.concat(want.filter(p => !cur.some(q => name(q) === name(p))));
    return keyPut(text, "", key, out.join(set.join));
  }
  if (add) {
    const have = keyLines(textLines(text), sec, key).map(l => l.value);
    if (have.includes(value)) return null;
  }
  return keyPut(text, sec, key, value, add);
}

// an env preset added to the env line of a wine.ini (its variables of the same
// names replaced), the line made where there is none
function envPut(text, value) { return guidePut(text, "wine", "", "env", value); }

// The guide: every key of the schema by what it is about, each with what it
// does, its values, its default, a line to write; the actions of [keys]; the
// sections; ready examples. Made of the schema, the recipe's defaults
// (bare_app_wine --defaults) and its game's values.
const GUIDE_GROUPS = [["controls", "Управление"], ["labels", "Подписи кнопок"], ["screen", "Экран"],
  ["launch", "Запуск и файлы"], ["env", "Окружение"], ["more", "Дополнительно"]];
// the sections each kind of recipe has (bare_app's wine.c, native.c)
const SECTIONS = { wine: ["keys", "labels", "labels.ru"], native: ["labels", "labels.ru", "env"] };
const SECTION_HELP = {
  "": "Общие ключи рецепта: строки до первого раздела.",
  keys: "Раздел [keys]: что делает в игре каждая кнопка и каждый стик приставки.",
  labels: "Раздел [labels]: подписи кнопок по-английски — что кнопка делает в игре (экран «Управление» в опциях игры на приставке).",
  "labels.ru": "Раздел [labels.ru]: подписи кнопок по-русски.",
  env: "Раздел [env]: переменные окружения игры, по строке «ИМЯ = значение»; имя пишется как есть, большие и малые буквы различаются.",
};
const ACTION_WORDS = { key: "Клавиши", mouse: "Мышь", pad: "Геймпад (как у Xbox 360)", special: "Особые", stick: "Режимы стиков" };
const LABEL_EXAMPLE = { labels: "jump", "labels.ru": "прыжок" };

// how a recipe is made, by its kind: a few lines (short) and the rest (more)
function guideIntro(kind) {
  const short = kind === "native" ? [
    "Рецепт своей программы (game.ini) — строки «ключ = значение». До первого раздела — общие ключи (запуск, экран, " +
      "кнопки keys и gamepad); [labels] и [labels.ru] — подписи кнопок; [env] — переменные окружения игры.",
    "needs (файлы, которые нужны игре) пишется по строке на файл.",
  ] : [
    "Рецепт игры Windows (wine.ini) — строки «ключ = значение». До первого раздела — общие ключи (экран, запуск, " +
      "файлы); [keys] — что делает каждая кнопка; [labels] и [labels.ru] — подписи кнопок.",
    "Списки reg, modes, saves пишутся по строке на значение.",
  ];
  return {
    short: short.concat(["«Сохранить» записывает только отличия от рецепта игры: её файл на карте не меняется."]),
    more: [
      "Строка с «;» или «#» в начале — комментарий: на игру не действует и не сохраняется; порядок строк тоже не " +
        "сохраняется — после сохранения текст снова собирается из рецепта игры.",
      "Удалённая строка перестаёт действовать: действует умолчание.",
      "Вернуть несохранённое — «Отменить изменения», всё как в рецепте игры — «Сбросить правки».",
      "Курсор на строке — её описание рядом с текстом; щелчок по ключу справочника — его строка в тексте или «Вставить строку».",
    ],
  };
}

function entryValues(e, acts, key) {
  if (e.type === "enum") return "одно из: " + e.values.join(", ");
  if (e.type === "bool") return "yes или no";
  if (e.type === "int" || e.type === "float")
    return (e.type === "int" ? "целое число" : "число") + (e.min !== undefined ? " от " + e.min + " до " + e.max : "") +
      ((e.also || []).length ? "; или " + e.also.join(", ") : "");
  if (e.type === "stick") {
    const ok = acts.filter(a => a.group === "stick" && (a.takes || []).includes(key)).map(a => a.name);
    return ok.length ? "одно из: " + ok.join(", ") : "режим стика (в описании)";
  }
  if (e.type === "keys") return "клавиша (вместе через «+»: ctrl+s), кнопка мыши, кнопка геймпада, magnify или none";
  if (e.type === "list") return "по строке на значение" + (e.item === "reg" ? ", KEY\\NAME=DATA" : "");
  return "";	// text (its form: the example)
}

function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }

function guideModel(schema, kind, r) {
  const list = (kind === "native" ? schema.game : schema.wine) || [];
  const acts = schema.actions || [];
  const defs = r.defaults || {}, base = r.base || {};
  const ctl = {};
  for (const c of schema.controls || []) ctl[c.key] = c;
  const pairs = (r.player_controls || {}).pairs || [];
  const groups = GUIDE_GROUPS.map(([id, title]) => ({ id, title, words: [], entries: [], presets: [] }));
  const group = id => groups.find(g => g.id === id) || groups[groups.length - 1];
  for (const e of list) {
    const sec = e.section, key = e.key;
    const d = (defs[sec] || {})[key];
    const c = kind !== "native" || sec ? ctl[key] : null;
    const b = (base[sec] || {})[key];
    const value = e.hidden ? "" : e.example !== undefined ? e.example : sec.startsWith("labels") ? LABEL_EXAMPLE[sec] :
      d !== undefined ? (Array.isArray(d) ? d[0] : d) : e.values ? e.values[0] : e.type === "bool" ? "yes" :
        e.type === "keys" ? "esc" : e.min !== undefined ? String(e.min) : "";
    const x = c && sec === "keys" ? pairs.find(p => p.from === key) : null;
    const notes = [c && sec === "keys" ? c.note : null,
      c && sec === "keys" && c.needs ? Object.entries(c.needs).map(([k, v]) => "действует, когда " + k + " = " + v).join("; ") : null,
      c && c.device === "start_select" && !schema.start_select ? "у этой приставки нет кнопок Select и Start" : null,
      x ? "у игрока на приставке: " + (x.to === "-" ? "ничего" : "как " + x.to.toUpperCase()) : null].filter(n => n);
    group(e.group).entries.push({
      id: sec + "/" + key, sec, key, name: (sec ? "[" + sec + "] " : "") + key, hint: e.hint, words: e.words || "",
      button: c && (sec === "keys" || sec.startsWith("labels")) ? c.ru : null, values: entryValues(e, acts, key),
      def: d === undefined || d === "" || (Array.isArray(d) && !d.length) ? null : shownValue(d),
      recipe: b === undefined ? null : shownValue(b), value, line: key + " = " + value, list: e.type === "list",
      hidden: !!e.hidden, required: !!e.required, notes: notes.map(n => cap(n) + "."),
      compact: sec === "keys" && e.type === "keys" ? "button" : sec.startsWith("labels") ? "label" : null,
      when: c && sec === "keys" && c.needs ? Object.entries(c.needs).map(([k, v]) => k + " = " + v).join(", ") : null,
      other: [c && sec === "keys" ? c.note : null, x ? "у игрока: " + (x.to === "-" ? "ничего" : "как " + x.to.toUpperCase()) : null]
        .filter(n => n),
    });
  }
  const g = id => groups.find(x => x.id === id);
  if (kind !== "native") {
    g("controls").words.push(SECTION_HELP.keys);
    const pc = r.player_controls || {};
    if (pc.value) g("controls").words.push("Своя перестановка кнопок игрока на приставке: " + pc.value +
      ". Её можно перенести в рецепт кнопкой «Перенести управление игрока в рецепт» внизу.");
    g("controls").actions = Object.keys(ACTION_WORDS).map(k => [ACTION_WORDS[k], acts.filter(a => a.group === k).map(a =>
      a.name + (k === "stick" && a.takes ? " (" + a.takes.join(", ") + ")" : ""))]).filter(a => a[1].length);
    g("env").presets = schema.env_presets || [];
  } else {
    g("controls").words.push("Кнопки у своей программы — её собственные: ключ keys (кнопки как клавиши SDL) и ключ " +
      "gamepad (игровой контроллер SDL), по паре «кнопка=…» через запятую.");
    g("env").words.push(SECTION_HELP.env);
    g("env").entries.push({ id: "env/*", sec: "env", key: "SDL_BAREAPP_GL_ASYNC", name: "[env] ИМЯ", hint:
      "Переменная окружения игры: «ИМЯ = значение». Пример: картинку GPU приставка читает кадром позже, и следующий кадр " +
      "игры идёт одновременно с работой GPU над этим (DOOM 3).", words: "переменная окружения, окружение, env",
    values: "текст", def: null, recipe: null, value: "1", line: "SDL_BAREAPP_GL_ASYNC = 1", list: false, any: true, notes: [] });
  }
  if ((schema.obsolete || []).length) g("more").words.push("Больше не используются: " + schema.obsolete.join(", ") +
    " (подсказки при запуске игры больше нет). Такие строки старых рецептов ничего не делают, их можно удалить.");
  return groups.filter(x => x.entries.length || x.words.length);
}

function shownValue(v) { return Array.isArray(v) ? v.join("; ") : v; }

// the search of the guide: the entries that have the query, best first (the key's
// name, its words for the search, the button's name, then the rest of what it says)
function guideSearch(groups, q) {
  q = q.trim().toLowerCase();
  if (!q) return [];
  const out = [];
  for (const g of groups)
    for (const e of g.entries) {
      const key = e.key.toLowerCase(), words = (e.words || "").toLowerCase().split(/\s*,\s*/).filter(w => w);
      const score = key === q ? 100 : key.startsWith(q) ? 90 : words.some(w => w === q) ? 85 :
        words.some(w => w.startsWith(q)) ? 75 : words.some(w => w.includes(q) || q.includes(w)) ? 65 :
          e.name.toLowerCase().includes(q) ? 60 : (e.button || "").toLowerCase().includes(q) ? 50 :
            [e.hint, e.values, e.def].filter(x => x).join(" ").toLowerCase().includes(q) ? 20 : 0;
      if (score) out.push([score, e.id]);
    }
  return out.sort((a, b) => b[0] - a[0]).map(x => x[1]);
}

// the examples «хочу → что написать»: lines [section, key, value] given by
// guidePut() (a set of pairs: those pairs only)
function guideExamples(kind) {
  if (kind === "native") return [
    { want: "Кнопку — как клавишу", lines: [["", "keys", "f2=F9, f3=F5"]], words: "keys: «кнопка=клавиша SDL» через запятую; кнопки, которых нет в примере, остаются как были." },
    { want: "Кнопку геймпада — по-другому", lines: [["", "gamepad", "f3=guide"]], words: "gamepad: «кнопка=кнопка игрового контроллера SDL»; остальные пары остаются." },
    { want: "Ограничить кадры", lines: [["", "fps_limit", "30"]], words: "Не больше 30 кадров в секунду; none — без предела." },
    { want: "Растянуть на весь экран", lines: [["", "scale", "stretch"]], words: "fit — с полями, stretch — весь экран, integer — целый масштаб." },
    { want: "Подписать кнопку по-русски", lines: [["labels.ru", "a", "прыжок"]], words: "Подпись видна на экране «Управление» в опциях игры." },
    { want: "Добавить переменную окружения", lines: [["env", "SDL_BAREAPP_GL_ASYNC", "1"]], words: "Раздел [env], «ИМЯ = значение»." },
    { want: "Вернуть как было", lines: [], words: "Удалите строку — ключ перестанет действовать. «Сбросить правки» — рецепт игры как был." },
  ];
  return [
    { want: "Переназначить кнопку", lines: [["keys", "y", "esc"]], words: "Кнопка Y — клавиша Esc. Клавиши вместе — через «+»: ctrl+s." },
    { want: "Правый стик — мышь", lines: [["keys", "rstick", "mouse"]], words: "Курсор правым стиком (медленнее левого); скорость — cursor_speed." },
    { want: "Сменить разрешение", lines: [["", "mode", "1024x768"]], words: "Режим рабочего стола Windows; если игра переключается сама — ещё строки modes." },
    { want: "Ограничить кадры", lines: [["", "fps_limit", "30"]], words: "Не больше 30 кадров в секунду: ровнее, меньше нагрев; none — без предела." },
    { want: "Подписать кнопку по-русски", lines: [["labels.ru", "y", "меню"]], words: "Подпись видна на экране «Управление» в опциях игры." },
    { want: "Добавить переменную окружения", lines: [["", "env", "WINEBARE_FPS=1"]], words: "env — «ИМЯ=значение» через пробел; остальные переменные остаются; WINEBARE_FPS=1 пишет кадры в секунду в журнал." },
    { want: "Вернуть как было", lines: [], words: "Удалите строку — ключ перестанет действовать (действует умолчание). «Сбросить правки» — рецепт игры как был." },
  ];
}

// an example done: its lines given in turn (null: the text already says so)
function examplePut(text, kind, x) {
  let r = null, t = text;
  for (const [s, k, v] of x.lines) { r = guidePut(t, kind, s, k, v); t = r.text; }
  return r && r.text !== text ? r : null;
}
// RECIPE-TEXT-END

function schemaOf(sec, key) {
  const list = W.r.kind === "native" ? W.schema.game : W.schema.wine;
  return list.find(e => e.section === sec.toLowerCase() && e.key === key.toLowerCase());
}

// the guide's entry of a key ([env] of a game.ini: its one entry for any name)
function entryOf(sec, key) {
  const all = (W.guide || []).flatMap(g => g.entries);
  return all.find(e => !e.any && e.sec === sec.toLowerCase() && e.key === key.toLowerCase()) ||
    (sec.toLowerCase() === "env" ? all.find(e => e.any) : null) || null;
}

// "Мои правки": the saved edits, each against the game's recipe ("было → стало", a
// key taken away); a line puts the cursor on its key in the editor
function renderEdits() {
  const box = $("#game-edits");
  if (!W.r || !W.r.editable) { box.hidden = true; return; }
  box.hidden = false;
  const items = [];
  for (const [sec, keys] of Object.entries(W.r.layer || {}))
    for (const [key, v] of Object.entries(keys)) {
      const was = ((W.r.base || {})[sec] || {})[key];
      const gone = v === "" || (Array.isArray(v) && !v.length);
      const name = (sec ? "[" + sec + "] " : "") + key;
      items.push(h("li", null, h("a", { href: "#", onclick: e => { e.preventDefault(); goKey(sec, key); } }, h("code", null, name)),
        ": ", gone ? h("span", null, shown(was), " → ", h("i", null, "удалён")) :
          h("span", null, was === undefined ? h("i", null, "не было") : shown(was), " → ", h("b", null, shown(v)))));
    }
  const reset = h("button", { id: "game-reset", class: "secondary", type: "button", onclick: () => resetGame() }, "Сбросить правки");
  reset.disabled = !!W.busy || W.r.layer_version === "none";
  reset.title = W.r.layer_version === "none" ? "правок нет: рецепт игры как есть" : "убрать все правки: рецепт игры как был";
  box.replaceChildren(...[h("div", { class: "row-head" }, h("h3", null, "Мои правки"), reset),
    W.r.layer_problem && !W.r.layer ? h("p", { class: "small bad" }, "Файл правок не читается: " + W.r.layer_problem) :
      items.length ? h("ul", null, items) : h("p", { class: "small" }, "правок нет: действует рецепт игры как есть"),
    textDirty() ? h("p", { class: "small dirty" }, "В тексте есть несохранённые изменения: здесь — то, что сохранено.") : null]
    .filter(x => x));
}

// the n-th line (from 1) of the editor selected and in sight
function goLine(ta, n) {
  const lines = ta.value.split("\n");
  if (n < 1 || n > lines.length) return;
  let start = 0;
  for (let i = 0; i < n - 1; i++) start += lines[i].length + 1;
  ta.focus({ preventScroll: true });
  ta.setSelectionRange(start, start + lines[n - 1].length);
  W.cursorSeen = true;
  inSight(ta, n);
}

// line n of the editor in its view and the page's (a third down the window, not under the bar)
function inSight(ta, n) {
  const lh = parseFloat(getComputedStyle(ta).lineHeight) || 18;
  ta.scrollTop = Math.max(0, (n - 1) * lh - ta.clientHeight / 3);
  const y = ta.getBoundingClientRect().top + (n - 1) * lh - ta.scrollTop;
  if (y < 60 || y > innerHeight - 120) window.scrollBy(0, y - innerHeight / 3);
  if (W.gutterSync) W.gutterSync();
}

// a change of the editor's text as one edit the browser can undo (Ctrl+Z), the
// value of the line it made selected
function applyText(ta, res) {
  const ed = diffEdit(ta.value, res.text);
  ta.focus({ preventScroll: true });
  ta.setSelectionRange(ed.from, ed.to);
  let ok = false;
  try { ok = document.execCommand(ed.insert ? "insertText" : "delete", false, ed.insert); } catch (e) { ok = false; }
  if (!ok || ta.value !== res.text) {	// no editing command here: the text set, its input told
    ta.value = res.text;
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  }
  ta.setSelectionRange(res.from, res.to);
  W.cursorSeen = true;
  inSight(ta, res.n);
  W.pick = null;
  helpNow();
}

// a key of the guide, of "Мои правки" or of an error: its line in the editor if
// the text has it (the cursor on it), else the help shows it with «Вставить строку»
function goKey(sec, key) {
  if (W.tab !== "recipe") { W.tab = "recipe"; renderTab(); }
  const ta = W.textArea;
  if (!ta) return;
  const mine = keyLines(textLines(ta.value), sec, key);
  if (mine.length) {
    W.pick = null;
    goLine(ta, mine[0].n);
    helpNow();
    return;
  }
  W.pick = { sec, key };
  helpNow();
  const box = $("#key-help");
  if (box) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// The help by the editor: the key of the cursor's line (or the one picked), all
// the guide says of it, where it is or a button that writes its line; its entry
// in the guide marked (and in sight where the guide is a column of its own).
// A button of it changes only what it says (guidePut()) and gives a text the
// device takes as it is: none where the key has no value to write.
function helpNow() {
  const box = $("#key-help"), ta = W.textArea;
  if (!box || !ta) return;
  const lines = textLines(ta.value);
  const cur = lineOf(lines, ta.selectionStart);
  if (W.gutterMark) W.gutterMark(W.cursorSeen ? cur.n : 0);
  if (!W.cursorSeen && !W.pick) {	// the editor not yet visited: no line of a cursor
    box.replaceChildren(h("p", null, "Поставьте курсор на строку с ключом — здесь появится её описание. " +
      "Ключ в справочнике — щелчок по нему."));
    markEntry(null);
    return;
  }
  let sec, key;
  if (W.pick) ({ sec, key } = W.pick);
  else if (cur.kind === "key") { sec = cur.sec; key = cur.name; }
  if (key === undefined) {
    const words = cur.kind === "section" ? (SECTIONS[W.r.kind] || []).includes(cur.sec) ? SECTION_HELP[cur.sec] :
      "Раздел [" + cur.name + "]: у рецепта такого вида его нет, его ключи сохраняются как текст." :
      cur.kind === "comment" ? "Комментарий: на игру не действует и не сохраняется." :
        cur.kind === "bad" ? "Строка не читается: нужно «ключ = значение», «[раздел]» или комментарий («;» в начале)." :
          "Поставьте курсор на строку с ключом — здесь появится её описание. Ключ в справочнике — щелчок по нему.";
    box.replaceChildren(h("div", { class: "small" }, "Строка " + cur.n), h("p", null, words));
    markEntry(null);
    return;
  }
  const e = entryOf(sec, key);
  const mine = keyLines(lines, sec, key);
  const name = (sec ? "[" + sec + "] " : "") + key;
  const said = (...kids) => { box.replaceChildren(h("div", { class: "small" }, "Строка " + cur.n), h("p", null, h("code", null, name), ...kids));
    markEntry(null); };
  if (!e && !sec && (W.schema.obsolete || []).includes(key.toLowerCase()))
    return said(" — ключ больше не используется: подсказки при запуске игры больше нет. Строку можно удалить.");
  if (!e) return said(" — такого ключа справочник не знает: он сохраняется как текст, при сохранении будет замечание. " +
    "Проверьте, нет ли опечатки.");
  const k = e.any ? key : e.key, kind = W.r.kind;
  const put = (r, label, cls) => h("button", { type: "button", class: cls || null, onclick: () => applyText(ta, r) }, label);
  let where;
  if (mine.length) {
    const more = e.list && e.value ? guidePut(ta.value, kind, e.sec, k, e.value, true) : null;
    where = h("div", { class: "actions" }, h("span", { class: "small" }, "В тексте: строка " + mine.map(l => l.n).join(", ")),
      W.pick ? h("button", { class: "secondary", type: "button", onclick: () => goKey(sec, key) }, "Перейти к строке") : null,
      more ? put(more, "Добавить ещё строку «" + k + " = " + e.value + "»", "secondary") :
        e.list ? h("span", { class: "small" }, "Значение «" + e.value + "» уже есть: другую строку впишите сами.") : null);
  } else if (e.hidden || !e.value) {
    where = h("p", { class: "small" }, e.hidden ? "Вписывать не нужно." : "Впишите строку «" + k + " = …» сами: у ключа нет примера значения.");
  } else if (e.def !== null && e.def === e.value && !e.list) {
    where = h("div", { class: "actions" }, h("span", { class: "small" }, "Сейчас действует умолчание: " + e.def + "."),
      put(guidePut(ta.value, kind, e.sec, k, e.value, false), "Вписать «" + k + " = …», чтобы изменить", "secondary"));
  } else {
    where = h("div", { class: "actions" }, h("span", { class: "small" }, "В тексте этого ключа нет" +
      (e.def !== null && e.def !== undefined ? ": действует умолчание " + e.def : "") + "."),
    put(guidePut(ta.value, kind, e.sec, k, e.value, e.list), "Вставить строку «" + k + " = " + e.value + "»"));
  }
  box.replaceChildren(h("div", { class: "small" }, W.pick ? "Из справочника" : "Строка " + cur.n), entryBody(e, true), where);
  markEntry(e.id);
}

// what the guide says of a key: its name, what it does (full: also where its group
// says it once), its values, default, example, notes (sentences)
function entryBody(e, full, common) {
  const facts = [];
  if (e.values && (full || e.compact !== "button")) facts.push("Значение: " + e.values + ".");
  if (e.def !== null && e.def !== undefined) facts.push("По умолчанию: " + e.def + ".");
  if (full && e.recipe !== null && e.recipe !== undefined)
    facts.push(e.recipe === "" ? "В рецепте игры пусто." : "В рецепте игры: " + e.recipe + ".");
  facts.push(...(e.notes || []));
  return h("div", { class: "g-body" },
    h("div", { class: "g-head" }, h("code", { class: "g-name" }, e.name), e.button ? h("span", { class: "small" }, " — " + e.button) : null,
      e.required ? h("span", { class: "tag" }, "обязательный") : null),
    full || !common || !common.has(e.hint) ? h("div", { class: "g-hint" }, e.hint) : null,
    h("div", { class: "small" }, facts.join(" "), e.value ? [" Пример: ", h("code", null, e.line)] : null));
}

function markEntry(id) {
  const g = $("#guide");
  if (!g) return;
  for (const x of $$(".g-entry.here", g)) x.classList.remove("here");
  if (!id) return;
  const el = $$(".g-entry", g).find(x => x.dataset.id === id && !x.closest("[hidden]"));
  if (!el) return;
  el.classList.add("here");
  const sc = $(".guide-scroll", g);	// a column of its own (a wide window): its entry in sight there
  if (sc && sc.scrollHeight > sc.clientHeight + 4 && getComputedStyle(sc).overflowY !== "visible") {
    const a = el.getBoundingClientRect(), b = sc.getBoundingClientRect();
    if (a.top < b.top || a.bottom > b.bottom) sc.scrollTop += a.top - b.top - sc.clientHeight / 3;
  }
}

const WIDE = window.matchMedia ? matchMedia("(min-width: 1000px)") : { matches: true, addEventListener() {} };

// an entry of the guide, a link to its key (a button of [keys]: one line; a
// label: its button's name, a link of its own)
function guideEntry(e, common) {
  const go = ev => { ev.preventDefault(); goKey(e.sec, e.any ? e.key : e.key); };
  if (e.compact === "label")
    return h("a", { href: "#", class: "g-entry g-chip", "data-id": e.id, title: e.button || "", onclick: go }, e.key);
  if (e.compact === "button")
    return h("a", { href: "#", class: "g-entry g-row g-link", "data-id": e.id, onclick: go },
      h("code", { class: "g-name" }, e.key), " — " + e.button,
      h("span", { class: "small" }, [e.def !== null && e.def !== undefined ? " · умолч. " + e.def : "",
        e.when ? " (при " + e.when + ")" : "", ...(e.other || []).map(n => " · " + n)].join("")));
  return h("div", { class: "g-entry", "data-id": e.id }, h("a", { href: "#", class: "g-link", onclick: go }, entryBody(e, false, common)));
}

// «Как редактировать рецепт»: a column beside the editor (a wide window), a block
// under it that opens (a phone). First what to write for what is wanted, then how a
// recipe is made (folded), then every key by group; the search lists the keys that
// have the query, best first.
function guideBox() {
  const ta = W.textArea;
  const kind = W.r.kind;
  const d = h("details", { class: "guide", id: "guide" });
  d.open = WIDE.matches || !!W.guideOpen;
  d.addEventListener("toggle", () => { if (!WIDE.matches) W.guideOpen = d.open; });
  const search = h("input", { type: "search", class: "search", placeholder: "Поиск: разрешение, кадры, кнопка, env…",
    autocomplete: "off", "aria-label": "Поиск по справочнику" });
  search.value = W.guideQuery || "";
  const intro = guideIntro(kind);
  const introBox = h("details", { class: "g-intro" }, h("summary", null, "Как устроен рецепт"),
    intro.short.map(p => h("p", null, p)),
    h("details", { class: "g-more" }, h("summary", null, "подробнее"), intro.more.map(p => h("p", null, p))));
  const exBox = h("div", { class: "g-examples" }, h("h3", null, "Хочу — что написать"), h("ul", null, guideExamples(kind).map(x => {
    const lines = x.lines.map(([s, k, v]) => (s ? "[" + s + "] " : "") + k + " = " + v);
    const act = x.lines.length ? () => {
      const r = examplePut(ta.value, kind, x);
      if (r) applyText(ta, r);
      else banner("В тексте уже так: " + lines.join("; ") + ".");
    } : null;
    return h("li", { class: "g-ex" }, h("b", null, x.want), " → ", lines.flatMap((l, i) => [i ? " " : null, h("code", null, l)]),
      act ? h("button", { class: "secondary", type: "button", onclick: act }, "Вписать") : null,
      h("div", { class: "small" }, x.words));
  })));
  const groups = W.guide.map(g => {
    const count = {};
    for (const e of g.entries) count[e.hint] = (count[e.hint] || 0) + 1;
    const common = new Set(Object.keys(count).filter(k => count[k] >= 3));
    const plain = g.entries.filter(e => !e.compact), buttons = g.entries.filter(e => e.compact === "button");
    const labels = g.entries.filter(e => e.compact === "label");
    return h("section", { class: "g-group", "data-group": g.id }, h("h3", null, g.title),
      g.words.concat([...common]).map(w => h("p", { class: "small g-words" }, w)),
      (g.actions || []).length ? h("details", { class: "g-acts" }, h("summary", null, "Что можно назначить кнопке"),
        g.actions.map(([name, list]) => h("div", { class: "small" }, h("b", null, name + ": "), list.join(", ")))) : null,
      plain.map(e => guideEntry(e, common)),
      buttons.length ? h("div", { class: "g-buttons" }, buttons.map(e => guideEntry(e, common))) : null,
      ["labels.ru", "labels"].map(s => labels.some(e => e.sec === s) ? h("div", { class: "g-chips" },
        h("code", null, "[" + s + "]"), " ", labels.filter(e => e.sec === s).map(e => guideEntry(e, common))) : null),
      (g.presets || []).length ? h("details", { class: "g-presets" }, h("summary", null, "Заготовки env (" + g.presets.length + ")"),
        g.presets.map(p => h("div", { class: "preset" },
          h("button", { class: "secondary", type: "button", onclick: () => applyText(ta, envPut(ta.value, p.value)) }, "добавить"), " ",
          h("b", null, p.name), h("div", { class: "small" }, h("code", null, p.value), " — ", p.hint)))) : null);
  });
  const found = h("div", { class: "g-found", hidden: true });
  const all = groups.concat([exBox, introBox]);
  const filter = () => {
    const q = W.guideQuery || "";
    for (const s of all) s.hidden = !!q;
    found.hidden = !q;
    if (!q) return found.replaceChildren();
    const ids = guideSearch(W.guide, q);
    const byId = new Map(W.guide.flatMap(g => g.entries).map(e => [e.id, e]));
    found.replaceChildren(ids.length ? h("h3", null, "Найдено: " + ids.length) : h("p", { class: "small" }, "Ничего не нашлось."),
      ...ids.map(id => { const e = byId.get(id); return guideEntry(Object.assign({}, e, { compact: null }), null); }));
  };
  search.oninput = () => { W.guideQuery = search.value.trim(); filter(); };
  d.append(h("summary", null, "Как редактировать рецепт"),
    h("div", { class: "guide-scroll" }, h("h2", { class: "guide-title" }, "Как редактировать рецепт"), search, found,
      exBox, introBox, groups));
  filter();
  return d;
}

function recipeTab() {
  if (!W.r.editable) return [h("p", { class: "hint" }, "Файла рецепта у игры нет" + (W.r.base_path ? " (" + W.r.base_path + ")" : "") +
    ": править нечего.")];
  W.guide = guideModel(W.schema, W.r.kind, W.r);
  const ta = h("textarea", { class: "code", spellcheck: "false", autocomplete: "off", autocapitalize: "off",
    wrap: "off", "aria-label": "Текст рецепта " + (W.r.ini || "") });
  ta.value = W.text !== null && W.text !== undefined ? W.text : W.r.text || "";
  const gutter = h("pre", { class: "gutter", "aria-hidden": "true" });
  const bad = new Set((W.textErrors || []).map(e => e.line));
  let here = 0;
  // the numbers as far down as the text: room under them for the editor's
  // horizontal scroll bar (a long line), else its last lines are off theirs
  const fit = () => {
    const bar = Math.max(0, ta.offsetHeight - ta.clientHeight);
    if (gutter.dataset.bar !== String(bar)) { gutter.dataset.bar = bar; gutter.style.paddingBottom = "calc(8px + " + bar + "px)"; }
    gutter.scrollTop = ta.scrollTop;
  };
  const numbers = () => {
    const n = ta.value.split("\n").length;
    if (gutter.childElementCount !== n) {
      gutter.replaceChildren(...Array.from({ length: n }, (_, i) => h("span", { class: bad.has(i + 1) ? "bad" : null }, String(i + 1))));
      here = 0;
    }
    fit();
  };
  if (window.ResizeObserver) new ResizeObserver(() => fit()).observe(ta);
  W.gutterSync = () => { gutter.scrollTop = ta.scrollTop; };
  W.gutterMark = n => {
    if (here === n) return;
    const kids = gutter.children;
    if (kids[here - 1]) kids[here - 1].classList.remove("cur");
    if (kids[n - 1]) kids[n - 1].classList.add("cur");
    here = n;
  };
  ta.addEventListener("scroll", () => { gutter.scrollTop = ta.scrollTop; });
  ta.addEventListener("input", () => {
    W.text = ta.value;
    W.cursorSeen = true;
    note();
    numbers();
    helpNow();
  });
  // the help follows the cursor (keys, the mouse, a touch)
  for (const ev of ["keyup", "mouseup", "focus"]) ta.addEventListener(ev, () => { W.pick = null; W.cursorSeen = true; helpNow(); });
  // a Tab in the editor is a tab (the readers take it as a blank), not the next field
  ta.addEventListener("keydown", e => {
    if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !ta.readOnly) {
      e.preventDefault();
      document.execCommand("insertText", false, "\t");
    }
  });
  W.textArea = ta;
  W.cursorSeen = false;
  numbers();
  const errs = (W.textErrors || []).length ? h("div", { class: "text-errors", role: "alert" },
    h("b", null, "Не сохранено, исправьте:"), h("ul", null, W.textErrors.map(e => h("li", null,
      e.line ? h("a", { href: "#", onclick: ev => { ev.preventDefault(); W.pick = null; goLine(ta, e.line); helpNow(); } }, "строка " + e.line) :
        h("span", null, "весь текст"), ": " + e.text,
      e.key ? [" · ", h("a", { href: "#", class: "about", onclick: ev => { ev.preventDefault(); W.pick = { sec: e.key.sec, key: e.key.key };
        helpNow(); markEntry(entryOf(e.key.sec, e.key.key).id); const b = $("#key-help"); if (b) b.scrollIntoView({ block: "nearest" }); } },
      "о ключе «" + e.key.key + "» в справочнике")] : null)))) : null;
  const warns = (W.textWarnings || []).length ? h("div", { class: "small warns" }, "Замечания: ",
    W.textWarnings.flatMap((w, i) => {
      const l = w.key ? keyLines(textLines(ta.value), w.key.sec, w.key.name)[0] : null;
      return [i ? "; " : null, l ? h("a", { href: "#", onclick: ev => { ev.preventDefault(); W.pick = null; goLine(ta, l.n); helpNow(); } },
        "строка " + l.n) : null, l ? ": " : null, w.text];
    })) : null;
  const help = h("div", { class: "key-help", id: "key-help", "aria-live": "polite" });
  const guide = guideBox();
  WIDE.onchange = () => { const g = $("#guide"); if (g) g.open = WIDE.matches || !!W.guideOpen; };
  return [h("div", { class: "recipe" },
    h("div", { class: "recipe-main" },
      h("p", { class: "small" }, "Весь рецепт игры (" + (W.r.ini || "ini") + ") текстом. Комментарии (строки с ; или #) и " +
        "порядок строк не сохраняются: после сохранения текст снова собирается из рецепта игры с его комментариями."),
      errs, h("div", { class: "code-box" }, gutter, ta), warns),
    help, guide)];
}

let checkTimer = null, checkStream = null;

function stopCheck() {
  clearTimeout(checkTimer);
  checkTimer = null;
  if (checkStream) { checkStream.close(); checkStream = null; }
  for (const f of W.stop.splice(0)) f();
}

function padButton(name, label) {
  let down = false;
  const send = d => {
    if (d === down) return;
    down = d;
    api("POST", "/api/pad", { button: name, down: d }).catch(say);
  };
  const b = h("button", { class: "pad secondary" }, label || name.toUpperCase());
  b.addEventListener("pointerdown", e => { e.preventDefault(); b.setPointerCapture(e.pointerId); send(true); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, () => send(false));
  W.stop.push(() => send(false));
  return b;
}

function stickButton(stick, x, y, label) {
  let held = null;
  const push = () => api("POST", "/api/stick", { stick, x, y, ms: 300 }).catch(e => { say(e); release(); });
  const release = () => { clearInterval(held); held = null; };
  const b = h("button", { class: "pad secondary" }, label);
  b.addEventListener("pointerdown", e => {
    e.preventDefault(); b.setPointerCapture(e.pointerId);
    if (held) return;
    push(); held = setInterval(push, 300);
  });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, release);
  W.stop.push(release);
  return b;
}

// the picture of the check: the stream (mpegts.js, MSE) or a snapshot a second
const STREAM_OK = () => !!(window.mpegts && mpegts.isSupported());
const STREAM_NO_FRAME_MS = 8000;	// no picture in that time: back to snapshots
// why the stream has none of the game's sound (state.json stream.sound false):
// a game takes the sound's way when it starts (bare_app audio/route.h)
const SOUND_LATE = "Звука нет: игра запущена до включения потока. Перезапустите игру; чтобы звук был в потоке " +
  "сразу, включите на приставке настройку «Трансляция (RTSP)» (Настройки → Wi-Fi).";

function checkTab() {
  const img = h("img", { class: "shot", alt: "экран приставки" });
  const video = h("video", { class: "shot", muted: "", autoplay: "", playsinline: "" });
  video.muted = true;	// autoplay with sound is cut by browsers: sound by the button
  const shotNote = h("div", { class: "small" });
  const soundBtn = h("button", { class: "secondary", type: "button" }, "Включить звук");
  const soundNote = h("div", { class: "small bad", hidden: "" });
  const modeStream = h("input", { type: "radio", name: "check-mode", value: "stream" });
  const modeShot = h("input", { type: "radio", name: "check-mode", value: "shot" });
  const view = h("div", { class: "view" });
  const st = h("div", { class: "cards" });
  const logPre = h("pre", { class: "live" });
  const f = encodeURIComponent(W.folder);
  // gen: the showStream() whose player this is; any other start or stop
  // makes one still waiting for its POST stale
  let player = null, mode = null, noFrame = null, noAudio = false, soundWhy = null, gen = 0;
  // the button and the line under the picture as the stream's sound is
  const soundShow = () => {
    soundNote.hidden = !(mode === "stream" && soundWhy);
    soundNote.textContent = soundWhy || "";
    soundBtn.disabled = noAudio || !!soundWhy;
    soundBtn.title = soundWhy || "";
    if (noAudio) soundBtn.textContent = "Без звука";
    else soundBtn.textContent = video.muted ? "Включить звук" : "Выключить звук";
  };
  const lag = () => video.buffered.length ? video.buffered.end(video.buffered.length - 1) - video.currentTime : null;
  const streamStop = askOff => {
    gen++;
    clearTimeout(noFrame);
    noFrame = null;
    if (player) {
      try { player.pause(); player.unload(); player.detachMediaElement(); player.destroy(); } catch (e) { /* gone */ }
      player = null;
      if (askOff) api("POST", "/api/stream", { on: false }).catch(() => {});
    }
  };
  const showShots = why => {
    streamStop(true);
    mode = "shot";
    modeShot.checked = true;
    view.replaceChildren(img);
    soundBtn.hidden = true;
    soundShow();
    shotNote.textContent = why || "Снимок экрана обновляется раз в секунду, пока открыта эта вкладка.";
    if (why) shotNote.classList.add("bad"); else shotNote.classList.remove("bad");
  };
  const showStream = async () => {
    if (!STREAM_OK()) return showShots("Этот браузер не показывает поток (нет Media Source Extensions): снимки.");
    streamStop(false);
    const mine = ++gen;
    mode = "stream";
    modeStream.checked = true;
    shotNote.classList.remove("bad");
    shotNote.textContent = "Поток запускается…";
    view.replaceChildren(video);
    soundBtn.hidden = false;
    noAudio = false;
    soundShow();
    try { await api("POST", "/api/stream", { on: true }); }
    catch (e) {
      if (mine === gen) showShots("Поток не запустился (" + e.message + "): снимки раз в секунду.");
      return;
    }
    if (mine !== gen || mode !== "stream" || W.tab !== "check") {
      // left while it was asked for (snapshots, another tab): it is not
      // wanted, unless a newer start in this tab wants it
      if (mode !== "stream" || W.tab !== "check") api("POST", "/api/stream", { on: false }).catch(() => {});
      return;
    }
    player = mpegts.createPlayer({ type: "mpegts", isLive: true, url: "/api/stream.ts" }, {
      enableWorker: false, enableStashBuffer: false, lazyLoad: false, autoCleanupSourceBuffer: true,
      liveBufferLatencyChasing: true, liveBufferLatencyMaxLatency: 1.0, liveBufferLatencyMinRemain: 0.2,
      liveSync: true, liveSyncMaxLatency: 1.0, liveSyncTargetLatency: 0.4 });
    const p = player;
    p.on(mpegts.Events.ERROR, (type, detail, info) => {
      if (p !== player) return;
      showShots("Поток прервался (" + [type, detail, info && (info.msg || info.code)].filter(x => x).join(", ") +
        "): снимки раз в секунду. «Поток» — попробовать снова.");
    });
    p.on(mpegts.Events.LOADING_COMPLETE, () => {
      if (p !== player) return;
      showShots("Поток закончился (приставка его остановила): снимки раз в секунду. «Поток» — снова.");
    });
    p.on(mpegts.Events.MEDIA_INFO, mi => {
      if (p !== player || !mi) return;
      if (mi.hasAudio === false) { noAudio = true; soundShow(); }
    });
    p.attachMediaElement(video);
    p.load();
    const played = video.play();
    if (played && played.catch) played.catch(() => {});
    noFrame = setTimeout(() => {
      if (p === player && !(video.readyState >= 2 && video.currentTime > 0))
        showShots("Поток не показал ни кадра за " + STREAM_NO_FRAME_MS / 1000 + " с: снимки раз в секунду.");
    }, STREAM_NO_FRAME_MS);
  };
  soundBtn.onclick = () => {
    video.muted = !video.muted;
    if (!video.muted) video.play().catch(() => {});
    soundShow();
  };
  modeStream.onchange = () => { if (modeStream.checked) { localStorage.setItem("checkMode", "stream"); showStream(); } };
  modeShot.onchange = () => { if (modeShot.checked) { localStorage.setItem("checkMode", "shot"); showShots(); } };
  W.stop.push(() => { mode = null; streamStop(true); });
  const loop = async () => {
    try {
      const s = await api("GET", "/api/state");
      const run = s.running, sm = s.stream || {};
      st.replaceChildren(
        card("Игра", run ? (run === W.folder ? "идёт" : "идёт другая: " + run) + (s.minimized ? " (свёрнута)" : "") : "не запущена"),
        card("Кадров в секунду", run && s.fps !== null ? String(s.fps).replace(".", ",") : "—"),
        card("CPU игры", run && s.cpu_pct !== null ? s.cpu_pct + " % одного ядра" : "—"),
        card("GPU", run && s.gpu_pct !== null ? s.gpu_pct + " %" + (s.gpu_mhz ? ", " + s.gpu_mhz + " МГц" : "") : "—"),
        card("Память игры", run && s.mem_mb !== null ? s.mem_mb + " МБ" : "—"),
        card("Поток", sm.running ? "зрители: " + sm.viewers + ", " + sm.kbps + " кбит/с" : "не идёт"));
      // a game runs, the stream too, and its sound is not in it (an older
      // bare_app says nothing of it: no line)
      soundWhy = run && sm.running && sm.sound === false ? SOUND_LATE : null;
      soundShow();
    } catch (e) { /* the next second */ }
    if (mode === "stream" && player) {
      const l = lag();
      if (video.readyState >= 2 && video.currentTime > 0)
        shotNote.textContent = "Поток" + (l !== null ? ": в буфере " + l.toFixed(2).replace(".", ",") + " с" : "") +
          (video.muted ? ", звук выключен" : "") + ".";
    } else if (mode === "shot") {
      await new Promise(res => {
        const next = h("img");
        next.onload = () => {
          if (mode === "shot") { img.src = next.src; if (!shotNote.classList.contains("bad")) shotNote.textContent = "Снимок: " + new Date().toLocaleTimeString("ru-RU"); }
          res();
        };
        next.onerror = () => {
          if (mode === "shot" && !shotNote.classList.contains("bad")) shotNote.textContent = "Снимок не получился (bare_app не отвечает?).";
          res();
        };
        next.src = "/api/shot.png?w=480&t=" + Date.now();
      });
    }
    if (W.tab === "check" && location.hash.startsWith("#game/")) checkTimer = setTimeout(loop, 1000);
  };
  const act = what => async () => {
    try { const r = await api("POST", "/api/game/" + f + "/" + what); if (r.already) banner("Игра уже идёт."); }
    catch (e) { say(e); }
  };
  checkStream = new EventSource("/api/logs/" + f + "/live");
  checkStream.onmessage = m => {
    const e = JSON.parse(m.data);
    if (e.reset) logPre.textContent = "— новый запуск —\n";
    else logPre.textContent = (logPre.textContent + e.line + "\n").split("\n").slice(-500).join("\n");
    logPre.scrollTop = logPre.scrollHeight;
  };
  if (STREAM_OK() && localStorage.getItem("checkMode") !== "shot") showStream();
  else showShots(STREAM_OK() ? null : "Этот браузер не показывает поток: снимки раз в секунду.");
  if (!STREAM_OK()) modeStream.disabled = true;
  loop();
  const ss = W.schema.start_select;
  const dirs = (stick) => h("div", { class: "stick" }, h("div", { class: "small" }, stick === "stick" ? "Левый стик" : "Правый стик"),
    h("div", { class: "cross" }, h("span"), stickButton(stick, 0, -1, "▲"), h("span"),
      stickButton(stick, -1, 0, "◀"), h("span"), stickButton(stick, 1, 0, "▶"),
      h("span"), stickButton(stick, 0, 1, "▼"), h("span")));
  return [
    h("div", { class: "actions" },
      h("button", { onclick: guard(act("launch")) }, "Запустить"),
      h("button", { class: "secondary", onclick: guard(act("quit")) }, "Выйти из игры"),
      h("button", { class: "secondary", onclick: guard(act("options")) }, "Опции игры на приставке")),
    st,
    h("div", { class: "check" },
      h("div", null,
        h("div", { class: "actions mode" },
          h("label", null, modeStream, " Поток"), h("label", null, modeShot, " Снимок раз в секунду"), soundBtn),
        view, soundNote, shotNote),
      h("div", { class: "gamepad" },
        h("div", { class: "row" }, padButton("l2", "L2"), padButton("l1", "L1"), padButton("r1", "R1"), padButton("r2", "R2")),
        h("div", { class: "row" },
          h("div", { class: "cross" }, h("span"), padButton("up", "▲"), h("span"), padButton("left", "◀"), h("span"),
            padButton("right", "▶"), h("span"), padButton("down", "▼"), h("span")),
          h("div", { class: "cross" }, h("span"), padButton("x", "X"), h("span"), padButton("y", "Y"), h("span"),
            padButton("a", "A"), h("span"), padButton("b", "B"), h("span"))),
        h("div", { class: "row" }, ["f1", "f2", "f3", "f4", "f5", "f6"].map(n => padButton(n, n.toUpperCase())),
          ss ? padButton("select", "Select") : null, ss ? padButton("start", "Start") : null),
        h("div", { class: "row" }, dirs("stick"), dirs("rstick")),
        h("p", { class: "small" }, "Кнопка нажата, пока её держит мышь. F6 открывает быстрое меню приставки (закрыть игру — «Выйти из игры» выше); " +
          "стик держится в стороне, пока нажата стрелка."))),
    h("h3", null, "Журнал запуска (живьём)"), logPre];
}

// the recipe of the game as a zip for the SDK (scripts/recipe-import.py on the PC)
function exportTab() {
  const note = h("span", { class: "small" });
  const b = h("button", null, "Скачать рецепт (zip)");
  b.onclick = async () => {
    if (unsaved() && !confirm("Текст рецепта изменён и не сохранён: в рецепт попадёт только сохранённое. Продолжить?")) return;
    b.disabled = true;
    note.textContent = "Собираю…";
    try {
      let r;
      try {
        r = await fetch("/api/recipe/" + encodeURIComponent(W.folder) + "/export",
          { method: "POST", headers: Object.assign({}, FROM_PAGE) });
      } catch (e) { throw new Error("Приставка не отвечает. Проверьте кабель USB."); }
      if (!r.ok) {
        let j = null;
        try { j = await r.json(); } catch (e) { /* not JSON */ }
        throw new Error((j && j.error) || ("Ошибка " + r.status));
      }
      const cd = r.headers.get("Content-Disposition") || "";
      const m = cd.match(/filename\*=UTF-8''([^;]+)/);
      const name = m ? decodeURIComponent(m[1]) : "recipe-" + W.folder + ".zip";
      const url = URL.createObjectURL(await r.blob());
      const a = h("a", { href: url, download: name });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      note.textContent = "Скачан " + name + ".";
    } catch (e) { note.textContent = ""; say(e); }
    b.disabled = false;
  };
  return [
    h("p", null, "Рецепт игры для репозитория SDK: действующий " + (W.r.ini || "ini") +
      " (рецепт с сохранёнными правками), обложка, заготовка README.md, секция для games.manifest, " +
      "файлы с компьютера, которые рецепт берёт (needs.txt), и журнал последнего запуска."),
    h("p", { class: "small" }, "На компьютере: python3 scripts/recipe-import.py ФАЙЛ.zip в каталоге SDK — разложит " +
      "файлы в games/" + W.folder + "/ и допишет секцию в games/games.manifest; source и README заполняются руками."),
    h("div", { class: "actions" }, b, note)];
}

// ---- what is not saved, the saves of the recipe ----------------------------------

// What is not saved on the page of a recipe: the text changed (W.text other
// than the saved text, one mark). Any way off the page (a menu item, «←
// Мастерская», back and forward, closing the tab) with it asks first; the
// recipe's tabs keep it (back on «Рецепт», it is there). Every save names the
// layer's version the page read (W.r.layer_version): the device's layer changed
// meanwhile, nothing is written and the page asks what to do.
function textDirty() { return !!W.r && W.text !== null && W.text !== undefined && W.text !== W.r.text; }
function unsaved() { return !!(W.r && W.r.editable && textDirty()); }

// A change of the recipe on its way (W.busy: its promise, null: none): one at a
// time. Meanwhile its buttons are off (a second click or Enter sends nothing),
// the text, the guide, the tabs and "Мои правки" do not take input (inert), a
// way off the page waits for its answer instead of asking; once it has
// answered (saved, refused, the network gone, the time out) it is off again.
function busy(fn) {
  return (...args) => {
    if (W.busy) return Promise.resolve(false);
    W.busy = (async () => {
      try { return await fn(...args); } finally { W.busy = null; bar(); }
    })();
    bar();
    return W.busy;
  };
}

// the bar's buttons, the line beside them, what takes input: as the page's state is
function bar() {
  const b = !!W.busy;
  if (W.result && unsaved()) { W.result = false; banner(""); }
  const n = $("#game-note");
  if (n) n.textContent = b ? "Сохраняю…" : textDirty() ? "Текст изменён и не сохранён." : "Изменений нет.";
  const rv = $("#game-revert");
  if (rv) rv.disabled = b || !textDirty();
  const sv = $("#game-save");
  if (sv) sv.disabled = b || !textDirty();	// nothing changed: nothing to save
  // the bar: on «Рецепт», elsewhere while the text is not saved (its «Сохранить» in reach)
  const gb = $("#game-bar");
  if (gb && W.r) gb.hidden = !W.r.editable || (W.tab !== "recipe" && !textDirty() && !b);
  const rs = $("#game-reset");
  if (rs && W.r) rs.disabled = b || W.r.layer_version === "none";
  const was = $("#game-edits .dirty");
  if (!!was !== textDirty() && W.r && W.r.editable) renderEdits();
  if ($("#game-adopt")) $("#game-adopt").disabled = b;
  for (const id of ["#game-body", "#game-tabs", "#game-edits"]) if ($(id)) $(id).inert = b;
}
const note = bar;

// 1 строка, 2 строки, 5 строк
function plural(n, one, few, many) {
  const t = n % 10, hh = n % 100;
  return n + " " + (t === 1 && hh !== 11 ? one : t >= 2 && t <= 4 && (hh < 12 || hh > 14) ? few : many);
}

function savedWords(j) {
  return "Сохранено: " + (j.lines ? plural(j.lines, "строка", "строки", "строк") + " правок" :
    "правок нет, рецепт игры как есть") + (j.reloaded ? "" : " (bare_app не запущен: применится при его запуске)") +
    ". Действует со следующего запуска игры.";
}

// a change of the layer: the request with the version read; {status, j}
const REQUEST_MS = 30000;	// a change the device has not answered in this: given up
// A change given up (no answer): W.unsure {id, what, body}. Whether it went through
// is asked of the device at the next change (settleUnsure()): it keeps the id of
// the last one that did (GET's last_applied).
async function layerRequest(method, what, body, ctype, version) {
  const id = Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  const headers = Object.assign({ "X-Layer-Version": version || W.r.layer_version || "", "X-Request-Id": id }, FROM_PAGE);
  if (ctype) headers["Content-Type"] = ctype;
  const stop = new AbortController();
  const late = setTimeout(() => stop.abort(), REQUEST_MS);
  let r, j = null;
  try {
    r = await fetch("/api/recipe/" + encodeURIComponent(W.folder) + "/" + what, { method, headers, body, signal: stop.signal });
    try { j = await r.json(); } catch (e) { /* not JSON */ }
  } catch (e) {
    W.unsure = { id, what: method === "DELETE" ? "reset" : what, body };
    throw new Error(e.name === "AbortError" ? "Приставка не ответила за " + REQUEST_MS / 1000 + " с: записано ли, " +
      "пока неизвестно. При следующем сохранении страница сверится с приставкой." :
      "Приставка не отвечает. Проверьте кабель USB или Wi-Fi.");
  } finally { clearTimeout(late); }
  if (r.status === 401) location.reload();
  return { status: r.status, j: j || { error: "Ошибка " + r.status } };
}

// the device's layer changed after the page read it (409): its edits shown,
// then: save over it (again, with the version of now), read it again (this
// page's changes dropped: said so), or back to the page (nothing lost).
// "over": the request again; true: saved
async function conflict(j, what, again) {
  // what the banner says is of an earlier attempt (its error too: "не ответила
  // за 30 с", "не отвечает"): not over this one's question
  banner("");
  const v = await ask("Рецепт на приставке изменился", [
    h("p", null, "После того как эта страница прочитала рецепт, правки на приставке поменялись (другая вкладка, " +
      "другой компьютер или сама приставка). Ничего не записано, ваши изменения пока на странице."),
    h("p", { class: "small" }, "Правки на приставке сейчас:"),
    h("pre", { class: "modal-pre" }, j.layer_text ? j.layer_text.split("\n").filter(l => l && !l.startsWith(";")).join("\n") ||
      "(правок нет)" : "(правок нет)"),
    h("p", { class: "small" }, "«" + what + " поверх» заменит их вашими; «Перечитать» покажет то, что на приставке, " +
      "а ваши несохранённые изменения пропадут.")],
  [{ label: what + " поверх", value: "over" }, { label: "Перечитать", value: "reload", cls: "danger" },
    { label: "Отмена", value: null, cls: "secondary", focus: true }]);
  if (v === "over") return again(j.layer_version);
  if (v === "reload") { await loadGame(W.folder); banner("Рецепт прочитан заново: ваши несохранённые изменения отброшены."); }
  return false;
}

// After a change that got no answer: did it go through (the device's last_applied
// is its id, and nothing came after it)? Then what the page has now is what was
// sent: saved, nothing sent again (true). The page changed since: the version of
// now taken, what it has goes over it (false). Not through: as before (false).
async function settleUnsure() {
  const u = W.unsure;
  if (!u) return false;
  const j = await api("GET", "/api/recipe/" + encodeURIComponent(W.folder));
  W.unsure = null;
  const la = j.last_applied;
  if (!la || la.id !== u.id || la.layer_version !== j.layer_version) return false;
  const now = u.what === "text" ? (W.text !== null && W.text !== undefined ? W.text : W.r.text) : null;
  if (u.what === "reset" || now === u.body) {
    applied(j, u.what === "reset" ? "Правки сброшены (ответ приставки потерялся, но сброс прошёл)." :
      "Сохранено: ответ приставки потерялся, но запись прошла.");
    return true;
  }
  W.r.layer_version = j.layer_version;
  return false;
}

// a saved recipe (the server's answer): the page made of it anew
function applied(j, words) {
  W.r = j;
  W.text = null;
  W.textErrors = [];
  W.pick = null;
  gameHead();
  renderTab();
  note();
  banner(words);
  W.result = true;	// the banner says what came of a save: off once anything is unsaved again
}

// an error of the text that is about a key the guide knows: that key (its line
// in the text sent; an error of no line: the key it names in «»)
function errorKey(text, e) {
  if (e.line > 0) {
    const l = textLines(text)[e.line - 1];
    return l && l.kind === "key" && entryOf(l.sec, l.name) ? { sec: l.sec, key: l.name } : null;
  }
  const m = /«([^»]+)»/.exec(e.text || "");
  return m && entryOf("", m[1]) ? { sec: "", key: m[1] } : null;
}

// the server's remarks on a text, each with the key of its line in the text sent
// ({sec, name}): shown at that key's line of the text of now (after a save the text
// is made anew, its lines are others)
function warnKeys(text, warnings) {
  const ls = textLines(text);
  return (warnings || []).map(w => {
    const l = w.line > 0 ? ls[w.line - 1] : null;
    return { text: w.text, key: l && l.kind === "key" ? { sec: l.sec, name: l.name } : null };
  });
}

// the text saved: the server makes the layer of it; true: saved
async function textSave(version) {
  try { if (!version && await settleUnsure()) return true; } catch (e) { say(e); return false; }
  const text = W.text !== null && W.text !== undefined ? W.text : W.r.text;
  let res;
  try { res = await layerRequest("PUT", "text", text, "text/plain; charset=utf-8", version); }
  catch (e) { say(e); return false; }
  const j = res.j;
  if (res.status === 409 && j.code === "changed") return conflict(j, "Сохранить", textSave);
  if (res.status !== 200) {
    W.guide = W.guide || guideModel(W.schema, W.r.kind, W.r);
    W.textErrors = (j.errors || []).map(e => Object.assign({}, e, { key: errorKey(text, e) }));
    W.textWarnings = warnKeys(text, j.warnings);
    if (W.tab !== "recipe") W.tab = "recipe";
    renderTab();
    banner(j.error, true);
    const first = W.textErrors.find(e => e.line);
    if (first && W.textArea) { goLine(W.textArea, first.line); helpNow(); }
    return false;
  }
  W.textWarnings = warnKeys(text, j.warnings);	// (the text is made anew: their lines are found by their keys)
  const kept = j.comments_dropped ? " Комментарии и порядок строк не сохраняются: текст снова собран из рецепта игры." : "";
  applied(j, (j.unchanged ? "Изменений нет: правки рецепта остались как были." : savedWords(j)) + kept);
  return true;
}

const saveText = busy(textSave);

function dropText() {
  W.text = null;
  W.textErrors = [];
  W.textWarnings = [];
  note();
}

// «Отменить изменения»: the text as saved again
function revertText() {
  dropText();
  banner("");
  renderTab();
}

// leaving the page of the recipe (another page or game) with the text not
// saved: saved (its banner kept on the next page), dropped, or staying; false: stay
async function gameMayLeave() {
  if (W.busy) {	// a change on its way: nothing left to choose, its answer decides
    await W.busy;
    if (unsaved()) return false;	// refused: here, its error shown
    carryBanner = { text: $("#banner").textContent, bad: $("#banner").classList.contains("bad") };
    return true;
  }
  if (!unsaved()) return true;
  const v = await ask("Текст рецепта не сохранён", [h("p", null,
    "Вы изменили текст рецепта " + W.r.name + " и не сохранили его. Сохранить перед уходом?")],
  [{ label: "Сохранить", value: "save" }, { label: "Не сохранять", value: "drop", cls: "danger" },
    { label: "Остаться", value: null, cls: "secondary", focus: true }]);
  if (v === "save") {
    if (!(await saveText())) return false;
    carryBanner = { text: $("#banner").textContent, bad: false };
    return true;
  }
  if (v === "drop") { dropText(); return true; }
  return false;
}

function renderTab() {
  stopCheck();
  renderEdits();
  const t = W.tab;
  $$("#game-tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === t));
  const tabs = $("#game-tabs"), on = $("#game-tabs button.on");	// a phone: the tabs scroll, this one in sight
  if (on && tabs.scrollWidth > tabs.clientWidth) {
    const l = on.offsetLeft - tabs.offsetLeft, r = l + on.offsetWidth;
    if (l < tabs.scrollLeft) tabs.scrollLeft = l;
    else if (r > tabs.scrollLeft + tabs.clientWidth) tabs.scrollLeft = r - tabs.clientWidth;
  }
  if (t !== "recipe") { W.textArea = null; W.gutterMark = W.gutterSync = null; }
  const body = t === "recipe" ? recipeTab() : t === "export" ? exportTab() : checkTab();
  $("#game-body").replaceChildren(...body.filter(x => x));
  bar();
  if (t === "recipe") helpNow();
}

// a tab of the recipe chosen (its button, #game/F/TAB): the text not saved stays
function chooseTab(t) {
  if (t === W.tab) return;
  W.tab = t;
  renderTab();
}

function gameHead() {
  const r = W.r;
  const kinds = { wine: "игра Windows (wine.ini)", native: "своя программа (game.ini)", "built-in": "встроенная игра" };
  $("#game-title").textContent = r.name;
  $("#game-meta").textContent = kinds[r.kind] + (r.base_path ? " · рецепт " + r.base_path : "") +
    (r.layer ? " · правки " + r.layer_path : " · правок нет") + (r.running ? " · идёт сейчас" : "");
  if (r.layer_problem) banner("Файл правок не читается (" + r.layer_problem + "): сохраните заново или сбросьте.", true);
  else if (r.layer_state === "broken") banner("bare_app не принял правки: " + (r.layer_error || "?"), true);
  // a built-in game has no file of a recipe: no text to edit
  const tabs = r.kind === "built-in" ? ["check"] : ["recipe", "check", "export"];
  if (r.kind === "built-in")
    $("#game-meta").textContent += " · файла рецепта у неё нет: её настройки — в опциях игры на приставке";
  if (!tabs.includes(W.tab)) W.tab = tabs[0];
  $("#game-tabs").replaceChildren(...tabs.map(t => {
    const b = h("button", { class: "tab" }, TABS[t]);
    b.dataset.tab = t;
    b.onclick = () => chooseTab(t);
    return b;
  }));
  // only buttons move into [keys] (not an axis, a stick's sensitivity, the gyro)
  const buttons = W.schema.controls.filter(c => c.kind === "button" && !c.nolabel).map(c => c.key);
  $("#game-adopt").hidden = !(r.kind === "wine" && ((r.player_controls || {}).pairs || []).some(p =>
    buttons.includes(p.from) && (p.to === "-" || buttons.includes(p.to))));
}

async function loadGame(folder) {
  stopCheck();
  W.folder = folder;
  W.r = null;
  W.textArea = null;
  $("#game-edits").hidden = true;
  $("#game-bar").hidden = true;
  $("#game-body").replaceChildren(h("p", { class: "small" }, "Загружаю…"));
  try {
    if (!W.schema) W.schema = await api("GET", "/api/schema");
    W.r = await api("GET", "/api/recipe/" + encodeURIComponent(folder));
  } catch (e) { return say(e); }
  W.text = null; W.textErrors = []; W.textWarnings = []; W.pick = null; W.guideQuery = "";
  W.result = false; W.unsure = null;
  gameHead();
  renderTab();
}

async function resetRaw(version) {
  try { if (!version && await settleUnsure()) return true; } catch (e) { say(e); return false; }
  if (!version && !confirm("Сбросить все правки рецепта " + W.r.name + "? Останется рецепт игры как есть" +
    (textDirty() ? ", несохранённые изменения текста пропадут" : "") + ".")) return false;
  let res;
  try { res = await layerRequest("DELETE", "layer", undefined, null, version); } catch (e) { say(e); return false; }
  const j = res.j;
  if (res.status === 409 && j.code === "changed") return conflict(j, "Сбросить", resetRaw);
  if (res.status !== 200) { say(new Error(j.error)); return false; }
  W.textWarnings = [];
  applied(j, "Правки сброшены.");
  return true;
}

const resetGame = busy(resetRaw);

async function adoptRaw() {
  const pc = W.r.player_controls || {};
  if (!confirm("Перенести перестановку кнопок игрока (" + pc.value + ") в правки рецепта? Кнопки и подписи " +
    "перепишутся в [keys] и [labels], а своя перестановка игрока на приставке будет очищена " +
    "(инверсия осей и чувствительность стиков останутся у игрока). Несохранённые изменения текста пропадут.")) return;
  try {
    const r = await api("POST", "/api/recipe/" + encodeURIComponent(W.folder) + "/adopt-controls");
    applied(r, "Перенесено: " + r.moved.map(p => p.from + "→" + p.to).join(", ") +
      (r.kept.length ? "; осталось у игрока: " + r.kept.map(p => p.from + "=" + p.to).join(", ") : ""));
  } catch (e) { say(e); }
}
const adoptGame = busy(adoptRaw);

// #game/FOLDER[/TAB]: the same game shown already (only its tab in the address
// changed): that tab, nothing read again (its unsaved changes stay)
function gamePage(arg, same) {
  const [folder, tab] = arg.split("/");
  if (!folder) { location.hash = "#games"; return; }
  if (same && W.r && W.folder === folder) {
    if (TABS[tab]) chooseTab(tab);
    return;
  }
  if (TABS[tab]) W.tab = tab;
  loadGame(folder);
}
pages.game = gamePage;

// ---- saved games -----------------------------------------------------------

// a copy of saved games made on the device (game: a folder or "all"), then
// downloaded by the browser
async function makeCopy(game, note, busyText, doneText) {
  note.textContent = busyText;
  try {
    const r = await api("POST", "/api/saves/backup", { game });
    download("/api/saves/copy/" + r.where + "/" + encodeURIComponent(r.name));
    note.textContent = doneText(r.name);
    return r.name;
  } catch (e) {
    note.textContent = "";
    say(e);
    return null;
  }
}

const WHERE = { card: "карта игр, backups", data: "память приставки, backups" };

async function restoreCopy(c) {
  let m;
  try { m = await api("POST", "/api/saves/info", { where: c.where, name: c.name }); } catch (e) { return say(e); }
  const names = (m.games || []).map(g => g.name || g.folder).join(", ");
  const from = (m.unit ? "приставка " + m.unit + ", " : "") + (m.date || "").replace("T", " ").slice(0, 16);
  if (!confirm("Восстановить из копии " + c.name + " (" + from + "):\n" + names + "?\n\n" +
    "Нынешние сохранения " + (m.games && m.games.length > 1 ? "этих игр" : "этой игры") +
    " будут заменены сохранениями из копии. Игра не должна быть запущена.")) return;
  banner("Восстанавливаю…");
  try {
    const r = await api("POST", "/api/saves/restore", { where: c.where, name: c.name });
    banner("Восстановлено: " + (r.restored || []).join(", ") +
      ((r.warnings || []).length ? ". Замечания: " + r.warnings.join("; ") : ""));
    savesPage();
  } catch (e) { say(e); }
}

async function savesPage() {
  const list = $("#saves-list"), copies = $("#saves-copies");
  let r;
  try { r = await api("GET", "/api/saves"); } catch (e) { return say(e); }
  if (r.error) banner(r.error, true);
  const byGame = {};
  for (const c of r.copies) (byGame[c.folder] = byGame[c.folder] || []).push(c);
  const rows = r.games.filter(g => g.size || (byGame[g.folder] || []).length || g.available).map(g => {
    const note = h("div", { class: "small" });
    const n = (byGame[g.folder] || []).length;
    const dl = h("button", { class: "secondary", disabled: !g.size && !g.has_layer },
      "Скачать копию");
    dl.onclick = guard(() => makeCopy(g.folder, note,
      "Делаю копию…", name => "Готово: " + name + " (она же лежит в папке backups)").then(savesPage));
    return h("tr", null,
      h("td", { "data-label": "Игра" }, h("b", { class: "name" }, g.name),
        h("div", { class: "small" }, g.folder + (r.running === g.folder ? " — запущена" : ""))),
      h("td", { "data-label": "Сохранения" }, g.size ? mb(g.size) + " (" + filesWord(g.files) + ")" : "нет данных"),
      h("td", { "data-label": "Копий" }, n ? String(n) : "—"),
      h("td", { class: "acts" }, dl, note));
  });
  list.replaceChildren(rows.length ? h("table", { class: "resp" }, h("tr", null, h("th", null, "Игра"),
    h("th", null, "Сохранения"), h("th", null, "Копий"), h("th", null, "")), rows)
    : h("p", { class: "small" }, "Игр с сохранениями нет."));
  const names = Object.fromEntries(r.games.map(g => [g.folder, g.name]));
  const all = r.copies.slice().sort((a, b) => (b.date + b.name).localeCompare(a.date + a.name));
  copies.replaceChildren(all.length ? h("table", { class: "resp" }, h("tr", null, h("th", null, "Копия"), h("th", null, "Где"),
    h("th", null, "Размер"), h("th", null, "")),
  all.map(c => {
    const url = "/api/saves/copy/" + c.where + "/" + encodeURIComponent(c.name);
    const del = h("button", { class: "danger" }, "Удалить копию");
    del.onclick = guard(() => deleteCopy(c, names[c.folder] || (c.folder === "all" ? "все игры" : c.folder), url));
    const back = h("button", { class: "secondary" }, "Восстановить");
    back.onclick = guard(() => restoreCopy(c));
    return h("tr", null, h("td", { "data-label": "Копия" }, h("b", { class: "name" }, names[c.folder] || c.folder || c.name),
      h("div", { class: "small" }, copyDate(c) + (c.auto ? " · сделана сама после игры" : "")),
      h("div", { class: "small file" }, c.name)),
    h("td", { "data-label": "Где" }, WHERE[c.where] || c.where), h("td", { "data-label": "Размер" }, mb(c.size)),
    h("td", { class: "acts" }, h("a", { class: "button secondary", href: url }, "Скачать"), back,
      h("span", { class: "del-copy" }, del)));
  })) : h("p", { class: "small" }, "Копий пока нет."));
}

// 1 файл, 2 файла, 5 файлов
function filesWord(n) {
  const t = n % 10, hh = n % 100;
  return n + (t === 1 && hh !== 11 ? " файл" : t >= 2 && t <= 4 && (hh < 12 || hh > 14) ? " файла" : " файлов");
}

// a copy's date as its name says it (saves-GAME-YYYY-MM-DD_HH-MM-SS[-auto].zip)
function copyDate(c) {
  const m = /^(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)/.exec(c.date || "");
  return m ? m[3] + "." + m[2] + "." + m[1] + " " + m[4] + ":" + m[5] : c.date || "";
}

// «Удалить копию»: asked in a window of the page (the game, the date, the size;
// the focus on «Отмена»), then deleted on the device
async function deleteCopy(c, game, url) {
  const v = await ask("Удалить копию сохранений?", [
    h("p", null, "Копия будет удалена с приставки насовсем. Сохранения в самой игре это не затронет."),
    h("dl", { class: "facts" },
      h("dt", null, "Игра"), h("dd", null, game),
      h("dt", null, "Сделана"), h("dd", null, copyDate(c) + (c.auto ? " (сама после игры)" : "")),
      h("dt", null, "Размер"), h("dd", null, mb(c.size)),
      h("dt", null, "Где"), h("dd", null, WHERE[c.where] || c.where),
      h("dt", null, "Файл"), h("dd", { class: "file" }, c.name))],
  [{ label: "Отмена", value: null, cls: "secondary", focus: true }, { label: "Удалить копию", value: "del", cls: "danger" }]);
  if (v !== "del") return;
  try {
    await api("DELETE", url);
    banner("Копия " + c.name + " удалена.");
    savesPage();
  } catch (e) { say(e); }
}
pages.saves = savesPage;

// ---- reports ----------------------------------------------------------------

async function reportsPage() {
  const list = $("#reports-list");
  let r;
  try { r = await api("GET", "/api/reports"); } catch (e) { return say(e); }
  if (!r.reports.length) {
    list.replaceChildren(h("p", { class: "small" }, "Отчётов пока нет."));
    return;
  }
  list.replaceChildren(h("table", { class: "resp" }, h("tr", null, h("th", null, "Отчёт"), h("th", null, "Где"),
    h("th", null, "Размер"), h("th", null, "")),
  r.reports.map(x => {
    const url = "/api/reports/" + x.where + "/" + encodeURIComponent(x.name);
    const del = h("button", { class: "danger" }, "Удалить отчёт");
    del.onclick = guard(async () => {
      if (!confirm("Удалить отчёт " + x.name + "?")) return;
      try { await api("DELETE", url); reportsPage(); } catch (e) { say(e); }
    });
    return h("tr", null, h("td", null, h("span", { class: "file" }, x.name), h("div", { class: "small" }, when(x.time))),
      h("td", { "data-label": "Где" }, x.where === "card" ? "карта игр, reports" : "память приставки"),
      h("td", { "data-label": "Размер" }, mb(x.size)),
      h("td", { class: "acts" }, h("a", { class: "button secondary", href: url, target: "_blank" }, "открыть"),
        h("a", { class: "button secondary", href: url + "?download=1" }, "скачать"), del));
  })));
}
pages.reports = reportsPage;

// ---- update -----------------------------------------------------------------

// a version with its build number first ("сборка 478, 2026-11-30 ffeeddc"), as it
// was without one (systems and files made before build numbers)
const versionLabel = (build, version) => build ? "сборка " + build + (version ? ", " + version : "") : (version || "");

async function updateState() {
  const box = $("#update-state");
  try {
    const s = await api("GET", "/api/update/state");
    const run = s.ab.running;
    const other = run === "a" ? "b" : "a";
    const v = s.versions || {}, b = s.builds || {};
    const label = x => v[x] ? versionLabel(b[x], v[x]) : null;
    box.replaceChildren(card("Установлена (работает)", run ? (label(run) || "?") : "не из копии A или B"),
      card("Запасная", v[other] === null && s.busy ? "идёт обновление…" : (label(other) || "нет")));
    if (s.ab.ab_try && s.ab.ab_try !== "none" && s.ab.ab_try !== run)
      box.append(card("После перезагрузки", "запустится " + (label(s.ab.ab_try) || "запасная система")));
    $("#update-switch").disabled = !v[other];
  } catch (e) { say(e); }
}

async function updateFiles() {
  const list = $("#update-list");
  try {
    const r = await api("GET", "/api/update/files");
    if (r.problem) banner(r.problem, true);
    if (!r.files.length) {
      list.replaceChildren(h("p", { class: "small" }, "Нет. Перетащите файл обновления (.upd) выше."));
      return;
    }
    // the server's order: by build number, newest first, those without one last
    list.replaceChildren(...r.files.map(f => {
      const title = f.version || f.build ? versionLabel(f.build, f.version) : f.name;
      const info = h("pre", { class: "small", hidden: true });
      const ib = h("button", { class: "secondary" }, "сведения");
      ib.onclick = async () => {
        try {
          const i = await api("GET", "/api/update/info?file=" + encodeURIComponent(f.path));
          info.textContent = i.text;
          info.hidden = false;
        } catch (e) { say(e); }
      };
      const go = h("button", { disabled: !f.fits }, "Установить");
      go.onclick = guard(async () => {
        if (!confirm("Установить обновление (" + title + ")? Нынешняя система останется: если новая " +
            "не запустится, приставка вернётся к ней.")) return;
        try {
          const r2 = await api("POST", "/api/update/run", { file: f.path });
          $$("#update-list button").forEach(b => { b.disabled = true; });
          follow({ id: r2.job, kind: "update", title }, $("#update-job"), () => {
            updateState(); updateFiles();
          });
        } catch (e) { say(e); }
      });
      const del = h("button", { class: "danger", disabled: !f.removable }, "удалить файл");
      del.onclick = guard(async () => {
        if (!confirm("Удалить файл " + f.name + " с приставки?")) return;
        try { await api("DELETE", "/api/files/updates/" + encodeURIComponent(f.name)); updateFiles(); } catch (e) { say(e); }
      });
      return h("div", { class: "entry" }, h("div", { class: "title" }, title),
        h("div", { class: "meta" }, f.path + " · " + mb(f.size) +
          (f.older ? " · старее установленной" : "") + (f.fits && !f.build ? " · без номера сборки" : "") +
          (f.fits ? "" : " · не для этой приставки (" + (f.firmware || "?") + ")")),
        h("div", { class: "actions" }, go, ib, del), info);
    }));
  } catch (e) { say(e); }
}

function setupUpdate() {
  $("#update-reboot").onclick = guard(async () => {
    if (!confirm("Перезагрузить приставку сейчас?")) return;
    try { banner((await api("POST", "/api/reboot")).text); } catch (e) { say(e); }
  });
  $("#update-switch").onclick = guard(async () => {
    if (!confirm("Перезагрузить приставку с запасной системой? Нынешняя станет запасной.")) return;
    try { banner((await api("POST", "/api/update/switch")).text); } catch (e) { say(e); }
  });
}

pages.update = () => {
  updateState();
  updateFiles();
  resume("update", $("#update-job"), () => { updateState(); updateFiles(); });
};

// ---- start ------------------------------------------------------------------

$("#install-rescan").onclick = () => scanInstall();
$("#log-close").onclick = () => closeLog();
// «Переносить строки» of the log: the choice kept; none made: broken on a narrow
// window (a phone), scrolled inside the log on a wide one
{
  const wrap = $("#log-wrap"), kept = localStorage.getItem("logWrap");
  const set = on => { wrap.checked = on; logView.classList.toggle("wrap", on); };
  set(kept !== null ? kept === "1" : !!(window.matchMedia && matchMedia("(max-width: 699px)").matches));
  wrap.onchange = () => { localStorage.setItem("logWrap", wrap.checked ? "1" : "0"); set(wrap.checked); };
}
$("#game-save").onclick = () => saveText();
$("#game-revert").onclick = revertText;
$("#game-adopt").onclick = adoptGame;
$("#saves-all").onclick = guard(() => makeCopy("all", $("#saves-note"), "Делаю копию всей приставки…",
  name => "Готово: " + name + " (она же лежит в папке backups)").then(savesPage));
$("#report-make").onclick = guard(() => makeReport("", $("#report-note")).then(reportsPage));
setupDrops();
setupUpdate();
window.addEventListener("hashchange", show);
window.addEventListener("beforeunload", e => {
  if (uploading || unsaved() || W.busy) { e.preventDefault(); e.returnValue = ""; }
});
show();
