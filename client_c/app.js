const API = "http://127.0.0.1:8150";
let refs = null;
let profile = localStorage.getItem("profile_c") || "U4";
let picked = null;
let pageC1 = 1;
let pageC4 = 1;
let waiting = 0;
let pending = null;
let allCases = [];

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

function $(id) {
    return document.getElementById(id);
}

function code() {
    return "c-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
}

function esc(text) {
    return String(text).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
}

function link(ok) {
    $("link").textContent = ok ? "Связь с сервисом: есть" : "Связь с сервисом: нет";
    $("link").className = "link " + (ok ? "ok" : "err");
}

async function send(kind, body) {
    const mark = JSON.stringify([kind, body]);
    if (!pending || pending.mark !== mark) pending = {mark, code: code()};
    const data = await call("POST", "/api/commands", {commandId: pending.code, kind, author: profile, body});
    pending = null;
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

function report(error) {
    show("err", error.message);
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

async function loadRefs() {
    refs = await call("GET", "/api/refs");
    if (!refs.profiles.some(p => p.code === profile)) profile = refs.profiles[3].code;
    options($("profile"), refs.profiles, "code", "name");
    $("profile").value = profile;
}

async function showApproved() {
    const query = new URLSearchParams({role: profile, status: "approved", page: pageC1, size: $("p-size").value, sort: $("p-sort").value});
    if ($("p-q").value.trim()) query.set("q", $("p-q").value.trim());
    const data = await call("GET", "/api/cases?" + query);
    const body = $("p-table").querySelector("tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${esc(row.number)}</td><td>${esc(row.project)}</td><td>${row.version}</td><td>${row.items}</td><td>${esc(row.created_at.replace("T", " "))}</td>`;
        const cell = document.createElement("td");
        const button = document.createElement("button");
        button.textContent = "Собрать";
        button.onclick = () => openForm(row.number).catch(report);
        cell.appendChild(button);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("p-empty").hidden = data.total > 0;
    $("p-page").textContent = `${data.page} / ${data.pages} (всего ${data.total})`;
    $("p-prev").disabled = data.page <= 1;
    $("p-next").disabled = data.page >= data.pages;
}

async function openForm(caseId) {
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    picked = {caseId, version: data.version, project: data.project};
    $("p-form").hidden = false;
    $("p-title").textContent = `Дело ${caseId} (${data.project}), версия ${data.version}. Порядок строк задаёт порядок манифеста.`;
    const body = $("p-items").querySelector("tbody");
    body.innerHTML = "";
    for (const item of data.items) {
        const tr = document.createElement("tr");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.checked = true;
        check.dataset.file = item.file;
        check.className = "p-check";
        check.setAttribute("aria-label", "Включить " + item.file);
        const cells = [check, item.file, `${item.old_folder}/${item.old_name} → ${item.folder}/${item.name}`, Number(item.bytes || 0).toLocaleString("ru-RU")];
        cells.forEach((value, n) => {
            const td = document.createElement("td");
            if (n === 0) td.appendChild(value);
            else td.textContent = value;
            tr.appendChild(td);
        });
        const cell = document.createElement("td");
        for (const [text, step] of [["вверх", -1], ["вниз", 1]]) {
            const button = document.createElement("button");
            button.textContent = text;
            button.onclick = () => {
                const other = tr.parentElement.children[[...tr.parentElement.children].indexOf(tr) + step];
                if (!other) return;
                tr.parentElement.insertBefore(step < 0 ? tr : other, step < 0 ? other : tr);
            };
            cell.appendChild(button);
        }
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("p-form").scrollIntoView({block: "start"});
}

function manifestItems() {
    return [...$("p-items").querySelectorAll(".p-check")].filter(c => c.checked).map(c => c.dataset.file);
}

async function accept() {
    if (!picked) return;
    const manifest = manifestItems();
    if (!manifest.length) return show("err", "Отметьте хотя бы одну позицию");
    try {
        const data = await send("decide", {caseId: picked.caseId, version: picked.version, action: "accept", manifest, flat: $("p-flat").checked});
        show("ok", `Дело ${data.caseId} принято, снимок выпуска ${data.release}`);
        $("p-form").hidden = true;
        showApproved().catch(report);
    } catch (error) {
        show("err", error.message + (error.data.conflicts ? ": " + error.data.conflicts.join(", ") : "") + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
        if (error.data.current) showApproved().catch(report);
    }
}

async function returnCase() {
    if (!picked) return;
    const reason = $("p-reason").value.trim();
    if (!reason) return show("err", "Укажите причину возврата");
    try {
        const data = await send("decide", {caseId: picked.caseId, version: picked.version, action: "return", reason});
        show("ok", `Дело ${data.caseId} возвращено в B со статусом ${data.status}`);
        $("p-form").hidden = true;
        showApproved().catch(report);
    } catch (error) {
        show("err", error.message + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
    }
}

async function fillCaseSelectors() {
    const data = await call("GET", "/api/cases?role=" + profile + "&size=200");
    allCases = data.rows;
    for (const id of ["m-case", "k-case"]) {
        const current = $(id).value;
        const text = id === "m-case" ? $("m-q").value.trim().toLowerCase() : "";
        const list = allCases.filter(r => !text || r.number.toLowerCase().includes(text)).map(r => ({code: r.number, label: `${r.number} (${r.status}, v${r.version})`}));
        options($(id), list, "code", "label");
        if (list.some(r => r.code === current)) $(id).value = current;
    }
}

async function comparePaths() {
    const caseId = $("m-case").value;
    if (!caseId) return show("err", "Выберите дело");
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    const body = $("m-table").querySelector("tbody");
    body.innerHTML = "";
    let changed = 0;
    for (const item of data.items) {
        const tr = document.createElement("tr");
        const same = item.old_folder + "/" + item.old_name === item.folder + "/" + item.name;
        if (!same) changed++;
        tr.className = same ? "" : "changed";
        tr.innerHTML = `<td>${esc(item.file)}</td><td class="old">${esc(item.old_folder)}/${esc(item.old_name)}</td><td class="new">${esc(item.folder)}/${esc(item.name)}</td>` +
            `<td>${same ? "имя без изменений" : "имя изменено"}</td><td>${item.diverged ? "запись изменилась после согласования" : "актуальна"}</td>`;
        body.appendChild(tr);
    }
    $("m-summary").textContent = `Дело ${caseId}: позиций ${data.items.length}, с изменением имени ${changed}. Сопоставление по стабильным кодам файлов.`;
}

async function returnConflict(caseId, conflicts) {
    const reason = "Конфликт имён при сведении в одну папку: " + conflicts.join(", ");
    try {
        const data = await send("decide", {caseId, version: picked && picked.caseId === caseId ? picked.version : 0, action: "return", reason});
        show("ok", `Дело ${data.caseId} возвращено в B: ${data.status}`);
    } catch (error) {
        show("err", error.message + (error.data.current ? ` Актуальная версия: ${error.data.current.version}.` : ""));
        if (error.data.current) {
            picked = {caseId, version: error.data.current.version};
            show("err", "Основание обновлено до версии " + error.data.current.version + ". Нажмите «Вернуть конфликт имени» ещё раз.");
        }
    }
}

function showConflicts(caseId, conflicts) {
    const box = $("k-result");
    box.innerHTML = `<div class="card"><b>Совпадения имён при экспорте в одну папку</b>` +
        `<p class="conflict">Позиции с совпадением имён: ${conflicts.length ? conflicts.map(esc).join(", ") : "не обнаружены"}.</p>` +
        `<p class="muted">Признак конфликта ставится по имени независимо от размера. Возвращается в B только конфликт, прежние пути сохраняются в истории дела.</p>` +
        `<button id="k-return">Вернуть конфликт имени</button></div>`;
    $("k-return").onclick = () => returnConflict(caseId, conflicts);
}

async function checkLinks() {
    const caseId = $("k-case").value;
    if (!caseId) return show("err", "Выберите дело");
    const data = await call("GET", `/api/cases/${caseId}?role=${profile}`);
    picked = {caseId, version: data.version};
    const names = {};
    for (const item of data.items) {
        const key = $("k-flat").checked ? item.name.toLowerCase() : item.folder + "/" + item.name.toLowerCase();
        names[key] = (names[key] || []).concat(item.file);
    }
    showConflicts(caseId, Object.entries(names).filter(([, codes]) => codes.length > 1).flatMap(([, codes]) => codes));
}

async function showReleases() {
    const query = new URLSearchParams({page: pageC4, size: $("r-size").value, sort: $("r-sort").value});
    if ($("r-q").value.trim()) query.set("q", $("r-q").value.trim());
    const data = await call("GET", "/api/releases?" + query);
    const body = $("r-table").querySelector("tbody");
    body.innerHTML = "";
    for (const row of data.rows) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${esc(row.code)}</td><td>${esc(row.filter.caseId)}</td><td>${row.filter.version}</td><td>${esc(row.created_at.replace("T", " "))}</td><td>${esc(row.author_name)}</td>`;
        const cell = document.createElement("td");
        const button = document.createElement("button");
        button.textContent = "Открыть";
        button.onclick = () => openRelease(row.code).catch(report);
        cell.appendChild(button);
        tr.appendChild(cell);
        body.appendChild(tr);
    }
    $("r-empty").hidden = data.total > 0;
    $("r-page").textContent = `${data.page} / ${data.pages} (всего ${data.total})`;
    $("r-prev").disabled = data.page <= 1;
    $("r-next").disabled = data.page >= data.pages;
}

async function openRelease(codeName) {
    const data = await call("GET", "/api/releases/" + codeName);
    const details = await call("GET", `/api/cases/${data.filter.caseId}?role=${profile}`);
    const files = await call("GET", "/api/files?project=" + details.project + "&size=500");
    const current = {};
    for (const row of files.rows) current[row.code] = row.path;
    const rows = data.content.map((item, n) => {
        const now = current[item.file];
        const same = now === item.path;
        return `<tr class="${same ? "" : "changed"}"><td>${n + 1}</td><td>${esc(item.file)}</td><td class="old">${esc(item.path)}</td><td class="new">${esc(now || "запись не найдена")}</td><td>${same ? "путь прежний" : "путь изменился после выпуска"}</td></tr>`;
    }).join("");
    $("r-view").innerHTML = `<h3>Снимок ${esc(data.code)} по делу ${esc(data.filter.caseId)} (версия ${data.filter.version}), создан ${esc(data.created_at.replace("T", " "))}</h3>
        <table><thead><tr><th>№</th><th>Код</th><th>Путь в выпуске</th><th>Текущий путь</th><th>Сверка</th></tr></thead><tbody>${rows}</tbody></table>
        <p class="muted">Снимок сохранён вместе с делом и не пересчитывается: прежние пути остаются доступны для просмотра.</p>`;
}

const guards = {
    c1: () => !$("p-form").hidden && Boolean($("p-reason").value.trim()),
};

function switchScreen(id, force) {
    const current = document.querySelector("main section:not([hidden])").id;
    if (!force && id !== current && guards[current] && guards[current]() && !confirm("Есть несохранённый ввод. «Отмена» — остаться на форме, «ОК» — уйти и отказаться от ввода.")) return;
    if (id !== current && id === "c1") $("p-reason").value = "";
    for (const section of document.querySelectorAll("main section")) section.hidden = section.id !== id;
    for (const button of document.querySelectorAll("nav button")) button.classList.toggle("active", button.dataset.screen === id);
    const jobs = {c1: showApproved, c2: fillCaseSelectors, c4: showReleases};
    if (jobs[id]) jobs[id]().catch(report);
}

async function start() {
    await loadRefs();
    document.querySelectorAll("nav button").forEach(b => b.onclick = () => switchScreen(b.dataset.screen));
    $("profile").onchange = async () => {
        profile = $("profile").value;
        localStorage.setItem("profile_c", profile);
        await loadRefs();
        switchScreen(document.querySelector("main section:not([hidden])").id, true);
    };
    $("p-refresh").onclick = () => showApproved().catch(report);
    $("p-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageC1 = 1;
            showApproved().catch(report);
        }
    };
    $("p-sort").onchange = () => showApproved().catch(report);
    $("p-size").onchange = () => {
        pageC1 = 1;
        showApproved().catch(report);
    };
    $("p-prev").onclick = () => {
        pageC1--;
        showApproved().catch(report);
    };
    $("p-next").onclick = () => {
        pageC1++;
        showApproved().catch(report);
    };
    $("p-accept").onclick = accept;
    $("p-return").onclick = returnCase;
    $("m-show").onclick = () => comparePaths().catch(report);
    $("m-q").oninput = () => fillCaseSelectors().catch(report);
    $("k-check").onclick = () => checkLinks().catch(report);
    $("r-refresh").onclick = () => showReleases().catch(report);
    $("r-q").onkeydown = e => {
        if (e.key === "Enter") {
            pageC4 = 1;
            showReleases().catch(report);
        }
    };
    $("r-sort").onchange = () => showReleases().catch(report);
    $("r-size").onchange = () => {
        pageC4 = 1;
        showReleases().catch(report);
    };
    $("r-prev").onclick = () => {
        pageC4--;
        showReleases().catch(report);
    };
    $("r-next").onclick = () => {
        pageC4++;
        showReleases().catch(report);
    };
    switchScreen("c1");
    setInterval(() => fetch(API + "/api/status").then(r => link(r.ok), () => link(false)), 5000);
}

start().catch(report);
