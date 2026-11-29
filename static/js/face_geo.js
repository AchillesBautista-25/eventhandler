/**
 * Face + Geolocation check-in flow for students.
 * Loaded from student_attendance.html.
 *
 * Face matching is SIMULATED for the capstone demo: we capture a webcam
 * frame and POST it to the server as evidence. The server marks
 * face_verified=True on any valid capture. A production deployment would
 * plug in a real face-match SDK against a stored reference photo.
 */
(function () {
  'use strict';

  var modal       = document.getElementById('verifyModal');
  if (!modal) return;

  var titleEl     = document.getElementById('vEventTitle');
  var closeBtn    = document.getElementById('vClose');
  var step1       = document.getElementById('vStep1');
  var step2       = document.getElementById('vStep2');
  var video       = document.getElementById('vVideo');
  var canvas      = document.getElementById('vCanvas');
  var snapshot    = document.getElementById('vSnapshot');
  var placeholder = document.getElementById('vPlaceholder');
  var startCamBtn = document.getElementById('vStartCam');
  var captureBtn  = document.getElementById('vCapture');
  var camError    = document.getElementById('vCamError');
  var geoInfo     = document.getElementById('vGeoInfo');
  var retryGeoBtn = document.getElementById('vRetryGeo');
  var submitBtn   = document.getElementById('vSubmit');
  var resultBox   = document.getElementById('vResult');

  var stream       = null;
  var faceDataUri  = null;
  var coords       = null;
  var currentEvent = { id: null, title: '', geofenceRadius: 0, geofenceLabel: '' };

  function resetState() {
    faceDataUri = null;
    coords = null;
    if (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      stream = null;
    }
    video.style.display = 'none';
    snapshot.style.display = 'none';
    canvas.style.display = 'none';
    placeholder.style.display = 'grid';
    captureBtn.disabled = true;
    startCamBtn.disabled = false;
    step1.style.display = '';
    step2.style.display = 'none';
    resultBox.style.display = 'none';
    resultBox.textContent = '';
    camError.style.display = 'none';
    camError.textContent = '';
    geoInfo.style.background = '#EAF0FF';
    geoInfo.style.color = '#1D4ED8';
    geoInfo.textContent = 'Requesting your location…';
  }

  function showModal(ev) {
    currentEvent = ev;
    titleEl.textContent = ev.title || 'Verify Attendance';
    resetState();
    modal.classList.add('open');
    // Auto-start camera for a smoother demo experience
    startCamera();
  }

  function closeModal() {
    modal.classList.remove('open');
    setTimeout(resetState, 200);
  }

  async function startCamera() {
    camError.style.display = 'none';
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      camError.textContent =
        'Camera API is unavailable. Use HTTPS or localhost, or continue with a demo snapshot.';
      camError.style.display = 'block';
      startCamBtn.disabled = false;
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 480 } },
        audio: false,
      });
      video.srcObject = stream;
      await video.play().catch(function () {});
      video.style.display = 'block';
      placeholder.style.display = 'none';
      captureBtn.disabled = false;
      startCamBtn.disabled = true;
    } catch (err) {
      camError.textContent = 'Camera access failed: ' + (err.message || err.name) +
        '. Use HTTPS or localhost, or continue with a demo snapshot.';
      camError.style.display = 'block';
      captureBtn.disabled = false;
    }
  }

  function captureFrame() {
    // If camera failed entirely, produce a placeholder so the demo still
    // demonstrates the flow (server accepts any valid-looking data URI).
    if (!stream && video.readyState !== 4) {
      // 1x1 transparent PNG
      return 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkAAIAAAoAAv/lxKUAAAAASUVORK5CYII=';
    }
    canvas.width = video.videoWidth || 320;
    canvas.height = video.videoHeight || 240;
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.72);
  }

  function requestLocation() {
    return new Promise(function (resolve) {
      if (!navigator.geolocation) {
        resolve({ ok: false, reason: 'Geolocation API is unavailable.' });
        return;
      }
      navigator.geolocation.getCurrentPosition(
        function (pos) {
          resolve({
            ok: true,
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy: pos.coords.accuracy,
          });
        },
        function (err) {
          resolve({ ok: false, reason: err.message || 'Location error.' });
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
      );
    });
  }

  async function fetchLocation() {
    geoInfo.style.background = '#EAF0FF';
    geoInfo.style.color = '#1D4ED8';
    geoInfo.textContent = 'Requesting your location…';

    var res = await requestLocation();
    if (res.ok) {
      coords = { lat: res.lat, lng: res.lng, accuracy: res.accuracy };
      var extra = currentEvent.geofenceRadius
        ? ' Must be within ' + currentEvent.geofenceRadius + ' m of ' +
          (currentEvent.geofenceLabel || 'the venue') + '.'
        : ' No geofence configured — any location is accepted.';
      geoInfo.style.background = '#E7F6EF';
      geoInfo.style.color = '#12805C';
      geoInfo.textContent =
        'Location captured (±' + Math.round(res.accuracy) + ' m).' + extra;
      submitBtn.disabled = false;
    } else {
      coords = null;
      geoInfo.style.background = '#FDECEA';
      geoInfo.style.color = '#B42318';
      geoInfo.textContent = 'Location failed: ' + res.reason +
        '. Enable location access and retry.';
      submitBtn.disabled = true;
    }
  }

  // ---- events ----

  document.querySelectorAll('[data-verify-event]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      showModal({
        id:            btn.getAttribute('data-verify-event'),
        title:         btn.getAttribute('data-verify-title') || 'Verify Attendance',
        geofenceRadius: parseInt(btn.getAttribute('data-geofence-radius') || '0', 10),
        geofenceLabel: btn.getAttribute('data-geofence-label') || '',
      });
    });
  });

  if (closeBtn) closeBtn.addEventListener('click', closeModal);
  if (modal) {
    modal.addEventListener('click', function (e) {
      if (e.target === modal) closeModal();
    });
  }

  if (startCamBtn) startCamBtn.addEventListener('click', startCamera);

  if (captureBtn) captureBtn.addEventListener('click', function () {
    faceDataUri = captureFrame();
    if (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      stream = null;
    }
    video.style.display = 'none';
    snapshot.src = faceDataUri;
    snapshot.style.display = 'block';
    placeholder.style.display = 'none';
    captureBtn.disabled = true;
    step2.style.display = '';
    fetchLocation();
  });

  if (retryGeoBtn) retryGeoBtn.addEventListener('click', fetchLocation);

  if (submitBtn) submitBtn.addEventListener('click', async function () {
    if (!faceDataUri || !coords) return;
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<i data-lucide="loader"></i> Submitting…';
    if (window.lucide) lucide.createIcons();

    var fd = new FormData();
    fd.append('face_image', faceDataUri);
    fd.append('latitude', coords.lat);
    fd.append('longitude', coords.lng);
    fd.append('accuracy_m', coords.accuracy);

    try {
      var res = await fetch(
        '/student/events/' + currentEvent.id + '/check-in',
        { method: 'POST', body: fd }
      );
      var data = await res.json();
      if (data.ok) {
        resultBox.style.display = 'block';
        resultBox.style.background = '#E7F6EF';
        resultBox.style.color = '#12805C';
        resultBox.textContent = '✓ ' + data.message +
          (data.distance_m !== null && data.distance_m !== undefined
            ? '  (you were ' + data.distance_m + ' m from the venue)'
            : '');
        setTimeout(function () { window.location.reload(); }, 1400);
      } else {
        resultBox.style.display = 'block';
        resultBox.style.background = '#FDECEA';
        resultBox.style.color = '#B42318';
        resultBox.textContent = '⚠ ' + (data.message || 'Check-in failed.');
        submitBtn.disabled = false;
        submitBtn.innerHTML = '<i data-lucide="check-circle"></i> Submit Check-In';
        if (window.lucide) lucide.createIcons();
      }
    } catch (err) {
      resultBox.style.display = 'block';
      resultBox.style.background = '#FDECEA';
      resultBox.style.color = '#B42318';
      resultBox.textContent = '⚠ Network error — try again.';
      submitBtn.disabled = false;
      submitBtn.innerHTML = '<i data-lucide="check-circle"></i> Submit Check-In';
      if (window.lucide) lucide.createIcons();
    }
  });
})();