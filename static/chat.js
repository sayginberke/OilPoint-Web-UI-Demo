// OilPoint sohbet: hem yönetici asistan sayfası hem kullanıcı balonu bunu kullanır.
function initChat(root) {
  var log = root.querySelector(".chat-log");
  var form = root.querySelector("form");
  var input = form.querySelector("input");
  var history = [];
  var T = JSON.parse(root.getAttribute("data-text"));

  function add(role, text, tools) {
    var div = document.createElement("div");
    div.className = "msg " + role;
    var p = document.createElement("div");
    p.className = "bubble";
    p.textContent = text;            // düz metin: güvenli
    div.appendChild(p);
    if (tools && tools.length) {
      var chips = document.createElement("div");
      chips.className = "tools";
      chips.textContent = T.used + ": " + tools.join(" · ");
      div.appendChild(chips);
    }
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  function ask(question) {
    if (!question.trim()) return;
    add("user", question);
    history.push({ role: "user", content: question });
    input.value = "";
    var wait = add("assistant", T.thinking);
    wait.classList.add("wait");
    fetch(root.getAttribute("data-url"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: history })
    }).then(function (r) { return r.json(); }).then(function (data) {
      wait.remove();
      var reply = data.reply || T.error;
      var tags = (data.tool_labels || []).slice();
      if (data.mode) tags.unshift(data.mode === "gemini" ? "Gemini" : T.offline);
      if (data.mode === "offline" && data.note) tags.push("Gemini hatası: " + data.note);
      add("assistant", reply, tags);
      history.push({ role: "assistant", content: reply });
    }).catch(function () {
      wait.remove();
      add("assistant", T.error);
    });
  }

  form.addEventListener("submit", function (e) { e.preventDefault(); ask(input.value); });
  root.querySelectorAll("[data-q]").forEach(function (b) {
    b.addEventListener("click", function () { ask(b.getAttribute("data-q")); });
  });
  add("assistant", T.hello);
}

document.querySelectorAll("[data-chat]").forEach(initChat);

var toggle = document.getElementById("chat-toggle");
if (toggle) {
  toggle.addEventListener("click", function () {
    var panel = document.getElementById("chat-panel");
    var open = panel.hasAttribute("hidden");
    if (open) { panel.removeAttribute("hidden"); panel.querySelector("input").focus(); }
    else { panel.setAttribute("hidden", ""); }
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  });
}
