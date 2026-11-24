(function () {
  const qrReader = document.getElementById("qr-reader");
  if (!qrReader) return;
  const EVENT_ID = qrReader.dataset.eventId;
  const resultBox = document.getElementById("resultBox");
  const logList = document.getElementById("logList");
  const manualForm = document.getElementById("manualForm");
  const manualId = document.getElementById("manualId");

  function show(ok, msg) {
    resultBox.style.display = "block";
    resultBox.style.background = ok ? "#e6f6ee" : "#fdecec";
    resultBox.style.color = ok ? "#0b7a45" : "#b91c1c";
    resultBox.textContent = msg;
  }

  function initials(name) {
    return (name || "").split(" ").filter(Boolean).map(p => p[0]).join("").slice(0, 2).toUpperCase();
  }

  function prepend(student) {
    const el = document.createElement("div");
    el.className = "row";
    el.style.cursor = "default";
    el.innerHTML = `
      <span class="icon-box lg tint-brand" style="font-weight:700;font-size:11px">${initials(student.name)}</span>
      <span class="row-main">
        <span class="row-t">${student.name}</span>
        <span class="row-s">${student.school_id}</span>
      </span>
      <span class="badge ${student.status === 'LATE' ? 'is-bad' : 'is-ok'}">${student.status}</span>`;
    logList.prepend(el);
  }

  async function checkIn(sid) {
    if (!sid || !EVENT_ID) return;
    try {
      const res = await fetch("/attendance/checkin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_id: EVENT_ID, school_id: sid }),
      });
      const data = await res.json();
      if (data.ok) {
        show(true, "✅ " + data.message);
        prepend(data.student);
        if (navigator.vibrate) navigator.vibrate(80);
      } else {
        show(false, "⚠️ " + data.message);
      }
    } catch (err) {
      show(false, "Network error — try again.");
    }
  }

  if (manualForm) {
    manualForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const id = manualId.value.trim();
      if (id) { checkIn(id); manualId.value = ""; manualId.focus(); }
    });
  }

  let scanner = null;
  const startBtn = document.getElementById("startScan");
  if (startBtn) {
    startBtn.addEventListener("click", async () => {
      if (scanner) return;
      if (typeof Html5Qrcode === "undefined") { show(false, "QR library failed to load."); return; }
      scanner = new Html5Qrcode("qr-reader");
      try {
        await scanner.start(
          { facingMode: "environment" },
          { fps: 10, qrbox: 240 },
          (text) => checkIn(text.trim()),
          () => {}
        );
        startBtn.textContent = "Scanning…";
        startBtn.disabled = true;
        startBtn.style.opacity = "0.6";
      } catch (err) {
        show(false, "Camera unavailable: " + err);
        scanner = null;
      }
    });
  }
})();