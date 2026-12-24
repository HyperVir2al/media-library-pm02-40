const API = "http://127.0.0.1:8150";
let refs = null;
let profile = localStorage.getItem("profile_a") || "U1";
let project = localStorage.getItem("project_a") || "";
let picked = null;
let draft = JSON.parse(localStorage.getItem("draft_a") || "[]");
let draftCode = localStorage.getItem("draft_code_a") || "";
let openCase = null;
let pageA2 = 1;
let pageA4 = 1;
let waiting = 0;
let sending = false;
let pending = null;

const qs = sel => document.querySelector(sel);

function $(id) {
    return document.getElementById(id);
}

function code() {
    return "a-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
}

function esc(text) {
    return String(text).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
}

function link(ok) {
    $("link").textContent = ok ? "Связь с сервисом: есть" : "Связь с сервисом: нет";
    $("link").className = "link " + (ok ? "ok" : "err");
}

async function call(method, path, body) {
    const options = {method, headers: {"Content-Type": "application/json"}};
    if (body !== undefined) options.body = JSON.stringify(body);
    waiting++;
    $("wait").hidden = false;
    try {
        let response;
        try {
            response = await fetch(API + path, options);
        } catch {
            link(false);
            throw new Error("Нет связи с сервисом. Ввод сохранён, повторите отправку после восстановления связи.");
        }
        link(true);
        let data;
        try {
            data = await response.json();
        } catch {
            data = {error: "Сервис вернул ответ в неизвестном формате"};
        }
        if (!response.ok) {
            const error = new Error(data.error || response.statusText);
            error.status = response.status;
            error.data = data;
            throw error;
        }
        return data;
    } finally {
        waiting--;
        $("wait").hidden = waiting > 0;
    }
}

async function send(kind, body, fixed) {
    const mark = JSON.stringify([kind, body]);
    if (!fixed) {
        if (!pending || pending.mark !== mark) pending = {mark, code: code()};
        fixed = pending.code;
    }
    const data = await call("POST", "/api/commands", {commandId: fixed, kind, author: profile, body});
    if (pending && pending.code === fixed) pending = null;
    if (data.repeated) show("ok", "Это повтор отправки: сервис вернул ранее сохранённый ответ.");
    return data;
}

function show(kind, text) {
    const box = document.createElement("div");
    box.className = "msg " + kind;
    box.textContent = (kind === "ok" ? "Принято. " : "Отказ. ") + text;
    $("banner").appendChild(box);
    setTimeout(() => box.remove(), 12000);
}

function options(select, items, value, label) {
    select.innerHTML = "";
    for (const item of items) {
        const option = document.createElement("option");
        option.value = item[value];
        option.textContent = item[label];
        select.appendChild(option);
    }
}

function save() {
    localStorage.setItem("profile_a", profile);
    localStorage.setItem("project_a", project);
    localStorage.setItem("draft_a", JSON.stringify(draft));
}

function touchDraft() {
    draftCode = "";
    localStorage.removeItem("draft_code_a");
}

function tree(active, onPick) {
    const box = $("a2-tree");
    const current = refs.projects.find(p => p.code === project);
    box.innerHTML = `<b>${esc(current.code)}</b><ul>` + current.folders.map(f => `<li><button class="${f === active ? "on" : ""}">${esc(f)}</button></li>`).join("") + "</ul>";
    box.querySelectorAll("button").forEach(b => b.onclick = () => onPick(b.textContent));
}

function pathOf(file) {
    return file.folder + "/" + file.name;
}

function bytesText(n) {
    return Number(n || 0).toLocaleString("ru-RU");
}

function tail(name) {
    return name.slice(name.lastIndexOf(".") + 1).toLowerCase();
}

async function loadRefs() {
    refs = await call("GET", "/api/refs");
    if (!refs.profiles.some(p => p.code === profile)) profile = refs.profiles[0].code;
    options($("profile"), refs.profiles, "code", "name");
    $("profile").value = profile;
    options($("a1-project"), refs.projects, "code", "code");
    options($("a2-project"), refs.projects, "code", "code");
    if (!refs.projects.some(p => p.code === project)) project = refs.projects[0].code;
    $("a1-project").value = project;
    $("a2-project").value = project;
    const current = refs.projects.find(p => p.code === project);
    options($("a2-folder"), [{code: ""}, ...current.folders.map(f => ({code: f}))], "code", "code");
    options($("a2-target"), current.folders.map(f => ({code: f})), "code", "code");
}

async function showProjects() {
    const summary = await call("GET", "/api/summary?project=" + project);
    const data = await call("GET", "/api/files?project=" + project + "&size=200");
    const counts = {};
    for (const row of data.rows) counts[row.folder] = (counts[row.folder] || 0) + 1;
    const box = $("a1-folders");
    box.innerHTML = "";
    for (const name of refs.projects.find(p => p.code === project).folders) {
        const card = document.createElement("div");
        card.className = "card";
        card.innerHTML = `<b>${esc(name)}</b>Файлов: ${counts[name] || 0}`;
        box.appendChild(card);
    }
    const info = document.createElement("p");
    info.textContent = `Всего файлов: ${data.total}. Групп расширений: ${summary.text}.`;
    box.appendChild(info);
}

async function showFiles() {
    const query = new URLSearchParams({project, page: pageA2, size: $("a2-size").value, sort: ($("a2-desc").checked ? "-" : "") + $("a2-sort").value});
    for (const [param, id] of [["folder", "a2-folder"], ["q", "a2-q"]]) {
        if ($(id).value.trim()) query.set(param, $(id).value.trim());
    }
    const data = await call("GET", "/api/files?" + query);
    const body = qs("#a2-table tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.dataset.code = row.code;
        tr.innerHTML = `<td>${esc(row.code)}</td><td>${esc(row.path)}</td><td>${bytesText(row.bytes)}</td><td>${esc(row.ext)}</td>`;
        const button = document.createElement("button");
        button.textContent = "Выбрать";
        button.onclick = () => {
            picked = row;
            $("a2-picked").textContent = `Файл ${row.code}: ${row.path}, ${bytesText(row.bytes)} байт (путь до операции)`;
            $("a2-name").value = row.name;
            previewPath();
            markPicked();
        };
        const cell = document.createElement("td");
        cell.appendChild(button);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    markPicked();
    $("a2-count").textContent = `Совпадений: ${data.total}. Страница ${data.page} из ${data.pages}.`;
    $("a2-page").textContent = `${data.page} / ${data.pages}`;
    $("a2-prev").disabled = data.page <= 1;
    $("a2-next").disabled = data.page >= data.pages;
    tree($("a2-folder").value, folder => {
        $("a2-folder").value = folder;
        pageA2 = 1;
        showFiles();
    });
}

function markPicked() {
    for (const tr of qs("#a2-table tbody").querySelectorAll("tr")) {
        tr.classList.toggle("picked", Boolean(picked) && tr.dataset.code === picked.code);
    }
}

function previewPath() {
    if (!picked) return;
    const name = $("a2-name").value.trim();
    $("a2-preview").textContent = name
        ? `Станет: ${$("a2-target").value}/${name}   (до операции: ${picked.path})`
        : "Введите имя файла";
}

async function namesIn(folder) {
    const data = await call("GET", `/api/files?project=${project}&folder=${folder}&size=200`);
    return data.rows.map(r => ({code: r.code, name: r.name}));
}

function freeName(name, taken) {
    const cut = name.lastIndexOf(".");
    let n = 2;
    while (taken.includes((name.slice(0, cut) + "_" + n + name.slice(cut)).toLowerCase())) n++;
    return name.slice(0, cut) + "_" + n + name.slice(cut);
}

async function addToDraft() {
    if (!picked) return show("err", "Сначала выберите файл в A2");
    const folder = $("a2-target").value;
    const name = $("a2-name").value.trim();
    if (!name) return show("err", "Введите имя файла");
    if (tail(name) !== tail(picked.name)) return show("err", "Расширение менять нельзя. У файла расширение " + tail(picked.name));
    let others = [];
    try {
        others = (await namesIn(folder)).filter(r => r.code !== picked.code);
    } catch (error) {
        return show("err", error.message);
    }
    const taken = others.map(r => r.name.toLowerCase()).concat(draft.filter(d => d.folder === folder && d.file !== picked.code).map(d => d.name.toLowerCase()));
    const rival = others.find(r => r.name.toLowerCase() === name.toLowerCase());
    if (rival || taken.includes(name.toLowerCase())) {
        const free = freeName(name, taken);
        $("a2-name").value = free;
        previewPath();
        return show("err", `Коллизия в папке ${folder}: имя занято${rival ? " файлом " + rival.code : " позицией пакета"}. Свободное имя: ${free}`);
    }
    draft = draft.filter(d => d.file !== picked.code);
    draft.push({file: picked.code, folder, name, bytes: picked.bytes, old: picked.path});
    touchDraft();
    save();
    showDraft();
    show("ok", `Позиция ${picked.code} добавлена в пакет (${draft.length})`);
}

function showDraft() {
    const body = qs("#a3-table tbody");
    body.innerHTML = "";
    $("a3-empty").hidden = draft.length > 0;
    for (const [n, item] of draft.entries()) {
        const tr = document.createElement("tr");
        const clash = draft.filter(d => d.folder === item.folder && d.name.toLowerCase() === item.name.toLowerCase()).length > 1;
        tr.innerHTML = `<td>${esc(item.file)}</td><td class="old">${esc(item.old)}</td><td class="new">${esc(item.folder)}/${esc(item.name)}</td><td>${bytesText(item.bytes)}</td>` +
            `<td class="${clash ? "conflict" : ""}">${clash ? "да" : "нет"}</td>`;
        const cell = document.createElement("td");
        const button = document.createElement("button");
        button.textContent = "Убрать";
        button.onclick = () => {
            draft.splice(n, 1);
            touchDraft();
            save();
            showDraft();
        };
        cell.appendChild(button);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
}

async function sendDraft() {
    if (!draft.length) return show("err", "Пакет пуст");
    if (sending) return;
    sending = true;
    $("a3-send").disabled = true;
    if (!draftCode) {
        draftCode = code();
        localStorage.setItem("draft_code_a", draftCode);
    }
    const items = draft.map(d => ({file: d.file, folder: d.folder, name: d.name, bytes: d.bytes}));
    try {
        const data = await send("create_case", {project, items}, draftCode);
        const clashes = data.items.filter(i => i.conflict).map(i => i.file);
        draftCode = "";
        localStorage.removeItem("draft_code_a");
        draft = [];
        save();
        showDraft();
        show("ok", `Дело ${data.caseId} отправлено, версия ${data.version}, статус ${data.status}` + (clashes.length ? ". Конфликты имён: " + clashes.join(", ") : ""));
        switchScreen("a4");
    } catch (error) {
        show("err", error.message);
    } finally {
        sending = false;
        $("a3-send").disabled = false;
    }
}

async function showCases() {
    const query = new URLSearchParams({role: profile, page: pageA4, size: $("a4-size").value, sort: $("a4-sort").value});
    if ($("a4-status").value) query.set("status", $("a4-status").value);
    if ($("a4-q").value.trim()) query.set("q", $("a4-q").value.trim());
    const data = await call("GET", "/api/cases?" + query);
    const body = qs("#a4-table tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        if (openCase === row.number) tr.className = "picked";
        tr.innerHTML = `<td>${esc(row.number)}</td><td>${esc(row.status)}</td><td>${row.version}</td><td>${row.items}</td><td class="${row.conflicts ? "conflict" : ""}">${row.conflicts}</td><td>${esc(row.created_at.replace("T", " "))}</td>`;
        const cell = document.createElement("td");
        const button = document.createElement("button");
        button.textContent = "Открыть";
        button.onclick = () => openCaseDetails(row.number);
        cell.appendChild(button);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("a4-page").textContent = `${data.page} / ${data.pages} (всего ${data.total})`;
    $("a4-prev").disabled = data.page <= 1;
    $("a4-next").disabled = data.page >= data.pages;
    if (openCase) await openCaseDetails(openCase);
}

function revisionRows(revisions) {
    return revisions.map((r, n) => {
        const before = n ? revisions[n - 1].payload.items : [];
        const cells = (r.payload.items || []).map(item => {
            const old = before.find(p => p.file === item.file) || {};
            const mark = key => (key in old && old[key] !== item[key] ? "<mark>" + esc(item[key]) + "</mark>" : esc(item[key]));
            return `<li>${esc(item.file)}: ${mark("folder")}/${mark("name")}, ${mark("bytes")} байт</li>`;
        }).join("");
        return `<li>Редакция ${r.version} (${esc(r.created_at.replace("T", " "))}): <ul>${cells}</ul></li>`;
    }).join("");
}

async function openCaseDetails(caseId) {
    openCase = caseId;
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    const box = $("a4-details");
    const items = data.items.map(i => `<tr class="${i.diverged ? "changed" : ""}"><td>${esc(i.file)}</td><td class="old">${esc(i.old_folder)}/${esc(i.old_name)}</td><td class="new">${esc(i.folder)}/${esc(i.name)}</td><td>${bytesText(i.bytes)}</td><td class="${i.conflict ? "conflict" : ""}">${i.conflict ? "да" : "нет"}</td><td>${i.diverged ? "запись изменилась" : "актуальна"}</td></tr>`).join("");
    const events = data.events.map(e => `<li class="${e.kind}">${esc(e.moment.replace("T", " "))} — ${esc(e.kind)}${e.reason ? ": " + esc(e.reason) : ""} (${esc(e.author_name)})</li>`).join("");
    const fix = data.actions.includes("revise") ? `
        <h3>Исправить и отправить новую редакцию</h3>
        <table class="narrow"><thead><tr><th>Код</th><th>Папка</th><th>Имя</th></tr></thead><tbody>
        ${data.items.map((i, n) => `<tr><td>${esc(i.file)}</td><td><select data-fix-folder="${n}"></select></td><td><input data-fix-name="${n}" value="${esc(i.name)}"></td></tr>`).join("")}
        </tbody></table>
        <div class="actions"><button id="fix-send">Отправить исправление</button></div>` : "";
    box.innerHTML = `<h3>Дело ${esc(data.caseId)}, версия ${data.version}, статус ${esc(data.status)}</h3>
        <table><thead><tr><th>Код</th><th>Было</th><th>Станет</th><th>Байт</th><th>Конфликт</th><th>Состояние записи</th></tr></thead><tbody>${items}</tbody></table>
        <h3>Редакции дела <span class="muted">(изменённые поля выделены)</span></h3><ul>${revisionRows(data.revisions)}</ul>
        <h3>История</h3><ul class="events">${events}</ul>` + fix;
    if (!fix) return;
    const folders = refs.projects.find(p => p.code === data.project).folders;
    box.querySelectorAll("[data-fix-folder]").forEach(select => {
        options(select, folders.map(f => ({code: f})), "code", "code");
        select.value = data.items[select.dataset.fixFolder].folder;
        select.dataset.start = select.value;
    });
    box.querySelectorAll("[data-fix-name]").forEach(input => {
        input.dataset.start = input.value;
    });
    $("fix-send").onclick = async () => {
        const entries = [...box.querySelectorAll("[data-fix-name]")].map(input => {
            const n = input.dataset.fixName;
            return {file: data.items[n].file, folder: box.querySelector(`[data-fix-folder="${n}"]`).value, name: input.value.trim(), bytes: data.items[n].bytes};
        });
        try {
            const result = await send("revise_case", {caseId, version: data.version, items: entries});
            show("ok", `Исправление отправлено, версия ${result.version}, статус ${result.status}`);
            showCases();
        } catch (error) {
            show("err", error.message + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
            if (error.data.current) showCases();
        }
    };
}

const guards = {
    a2: () => Boolean(picked) && $("a2-name").value.trim() !== picked.name,
    a4: () => Boolean($("fix-send")) && [...$("a4-details").querySelectorAll("[data-fix-name], [data-fix-folder]")].some(field => field.value !== field.dataset.start),
};

function switchScreen(id) {
    const current = document.querySelector("main section:not([hidden])").id;
    if (id !== current && guards[current] && guards[current]() && !confirm("Есть несохранённый ввод. «Отмена» — остаться на форме, «ОК» — уйти и отказаться от ввода.")) return;
    for (const section of document.querySelectorAll("main section")) section.hidden = section.id !== id;
    for (const button of document.querySelectorAll("nav button")) button.classList.toggle("active", button.dataset.screen === id);
    if (id === "a1") showProjects().catch(report);
    if (id === "a2") showFiles().catch(report);
    if (id === "a3") showDraft();
    if (id === "a4") showCases().catch(report);
}

function report(error) {
    show("err", error.message);
}

async function start() {
    await loadRefs();
    document.querySelectorAll("nav button").forEach(b => b.onclick = () => switchScreen(b.dataset.screen));
    $("profile").onchange = async () => {
        profile = $("profile").value;
        save();
        await loadRefs();
        switchScreen(document.querySelector("main section:not([hidden])").id);
    };
    $("a1-project").onchange = () => {
        project = $("a1-project").value;
        $("a2-project").value = project;
        save();
        showProjects().catch(report);
    };
    $("a1-refresh").onclick = () => showProjects().catch(report);
    $("a2-refresh").onclick = () => {
        pageA2 = 1;
        showFiles().catch(report);
    };
    $("a2-folder").onchange = () => {
        pageA2 = 1;
        showFiles().catch(report);
    };
    $("a2-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageA2 = 1;
            showFiles().catch(report);
        }
    };
    $("a2-project").onchange = async () => {
        project = $("a2-project").value;
        $("a1-project").value = project;
        save();
        await loadRefs();
        pageA2 = 1;
        showFiles().catch(report);
    };
    $("a2-sort").onchange = () => showFiles().catch(report);
    $("a2-desc").onchange = () => showFiles().catch(report);
    $("a2-size").onchange = () => {
        pageA2 = 1;
        showFiles().catch(report);
    };
    $("a2-prev").onclick = () => {
        pageA2--;
        showFiles().catch(report);
    };
    $("a2-next").onclick = () => {
        pageA2++;
        showFiles().catch(report);
    };
    $("a2-target").onchange = previewPath;
    $("a2-name").oninput = previewPath;
    $("a2-add").onclick = addToDraft;
    $("a3-send").onclick = sendDraft;
    $("a3-clear").onclick = () => {
        draft = [];
        touchDraft();
        save();
        showDraft();
    };
    $("a4-refresh").onclick = () => {
        pageA4 = 1;
        showCases().catch(report);
    };
    $("a4-status").onchange = () => {
        pageA4 = 1;
        showCases().catch(report);
    };
    $("a4-sort").onchange = () => showCases().catch(report);
    $("a4-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageA4 = 1;
            showCases().catch(report);
        }
    };
    $("a4-size").onchange = () => {
        pageA4 = 1;
        showCases().catch(report);
    };
    $("a4-prev").onclick = () => {
        pageA4--;
        showCases().catch(report);
    };
    $("a4-next").onclick = () => {
        pageA4++;
        showCases().catch(report);
    };
    switchScreen("a1");
    setInterval(() => fetch(API + "/api/status").then(r => link(r.ok), () => link(false)), 5000);
}

start().catch(report);
