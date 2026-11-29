/**
 * Attendance Station — officer manual check-in only.
 * The QR camera flow has been retired in favour of student-initiated
 * face + geofence check-in; this script just supports officer walk-in
 * check-ins from the Attendance Station page.
 */
(function () {
  'use strict';

  var qrReader = document.getElementById('qr-reader');   // must NOT exist now
  var manualForm = document.getElementById('manualForm');
  if (!manualForm) return;

  var manualId  = document.getElementById('manualId');
  var resultBox = document.getElementById('resultBox');
  var logList   = document.getElementById('logList');
  var logCount  = document.getElementById('logCount');

  var EVENT_ID = document.body.dataset.eventId || (function () {
    // Fallback: read from the station page's URL /events/<id>/station
    var m = window.location.pathname.match(/\/events\/(\d+)\/station/);
    return m ? m[1] : null;
  })();

  function show(ok, msg) {
    resultBox.style.display = 'block';
    resultBox.style.background = ok ? '#E7F6EF' : '#FDECEA';
    resultBox.style.color = ok ? '#12805C' : '#B42318';
    resultBox.textContent = msg;
  }

  function initials(name) {
    return (name || '').split(' ').filter(Boolean)
      .map(function (p) { return p[0]; }).join('').slice(0, 2).toUpperCase();
  }

  function prepend(student) {
    var el = document.createElement('div');
    el.className = 'list-row';
    el.innerHTML =
      '<div class="avatar sm">' + initials(student.name) + '</div>' +
      '<div style="flex:1;min-width:0">' +
        '<p class="row-title" style="font-size:12.5px">' + student.name + '</p>' +
        '<p class="row-sub">' + student.school_id + ' · officer</p>' +
      '</div>' +
      '<div style="text-align:right;flex:0 0 auto">' +
        '<p style="font-size:10.5px;color:var(--muted);font-weight:600">' +
          student.time_in + '</p>' +
        '<span class="badge ' + (student.status === 'LATE' ? 'pending' : 'approved') +
          '" style="margin-top:3px">' + student.status + '</span>' +
      '</div>';
    if (logList.firstElementChild && !logList.firstElementChild.classList.contains('list-row')) {
      logList.innerHTML = '';
    }
    logList.prepend(el);
    if (logCount) {
      var n = logList.querySelectorAll('.list-row').length;
      logCount.textContent = n + ' total';
    }
  }

  async function checkIn(sid) {
    if (!sid || !EVENT_ID) return;
    try {
      var res = await fetch('/attendance/checkin', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_id: EVENT_ID, school_id: sid }),
      });
      var data = await res.json();
      if (data.ok) {
        show(true, '✓ ' + data.message);
        prepend(data.student);
        if (navigator.vibrate) navigator.vibrate(80);
      } else {
        show(false, '⚠ ' + data.message);
      }
    } catch (err) {
      show(false, '⚠ Network error — try again.');
    }
  }

  manualForm.addEventListener('submit', function (e) {
    e.preventDefault();
    var id = (manualId.value || '').trim();
    if (!id) return;
    checkIn(id);
    manualId.value = '';
    manualId.focus();
  });
})();