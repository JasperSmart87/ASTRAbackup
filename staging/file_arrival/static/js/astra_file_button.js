/* ASTRA_FILE_INBOX_UPLOAD: the button is inserted only when the status route says the switch is on.
   ASTRA_FILE_ARRIVAL_EVENT: saved and failed are stated. With arrival off, the line stays as before. */
(function () {
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text) node.textContent = text;
    return node;
  }
  function mount(arrival) {
    var area = document.querySelector(".input-area");
    if (!area || document.getElementById("file-btn")) return;
    var input = el("input");
    input.type = "file";
    input.id = "file-input";
    input.hidden = true;
    var button = el("button", null, "File");
    button.type = "button";
    button.id = "file-btn";
    button.title = "Give Astra a file";
    var line = el("span");
    line.id = "file-status";
    button.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      if (!input.files || !input.files[0]) return;
      var body = new FormData();
      body.append("file", input.files[0]);
      fetch("/api/file_upload", {method: "POST", body: body, credentials: "same-origin"})
        .then(function (response) { return response.json().then(function (payload) { return {ok: response.ok, payload: payload}; }); })
        .then(function (result) {
          var fact = (result.payload && (result.payload.fact || result.payload.path)) || "";
          if (arrival) {
            if (result.ok && result.payload && result.payload.saved) line.textContent = "Saved. " + fact;
            else line.textContent = "Failed. " + (fact || "the file was not saved");
          } else {
            line.textContent = fact;
          }
        })
        .catch(function () {
          line.textContent = arrival ? "Failed. the upload did not answer." : "";
        });
    });
    var send = document.getElementById("send-btn");
    if (send && send.parentNode === area) area.insertBefore(button, send.nextSibling);
    else area.appendChild(button);
    area.appendChild(input);
    area.appendChild(line);
  }
  fetch("/api/file_inbox_status", {credentials: "same-origin"})
    .then(function (response) { return response.ok ? response.json() : {on: false}; })
    .then(function (status) { if (status && status.on) mount(!!status.arrival); })
    .catch(function () {});
})();
