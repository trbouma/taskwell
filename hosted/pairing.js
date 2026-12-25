(() => {
  const button = document.querySelector("#camera");
  if (!button) return;
  const video = document.querySelector("#preview");
  const notice = document.querySelector("#notice");
  const input = document.querySelector("textarea");
  let stream;
  let attempt = 0;
  function stop() {
    ++attempt;
    stream?.getTracks().forEach(track => track.stop());
    stream = video.srcObject = null;
    video.hidden = true;
    button.textContent = "Scan QR code";
  }
  window.addEventListener("pagehide", stop);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  button.onclick = async () => {
    if (stream) return stop();
    const run = ++attempt;
    notice.textContent = "";
    try {
      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d", {willReadFrequently:true});
      const camera = await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment"}});
      if (run !== attempt) return camera.getTracks().forEach(track => track.stop());
      stream = video.srcObject = camera;
      button.textContent = "Stop camera";
      video.hidden = false;
      await video.play();
      while (run === attempt) {
        const scale = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));
        canvas.width = Math.round(video.videoWidth * scale);
        canvas.height = Math.round(video.videoHeight * scale);
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        const frame = context.getImageData(0, 0, canvas.width, canvas.height);
        const result = jsQR(frame.data, frame.width, frame.height, {inversionAttempts:"dontInvert"});
        if (run !== attempt) return;
        if (result) {
          stop();
          if (!/^acorn-connect:1:https:\/\/oakgate\.safebox\.dev:[a-f0-9]{64}$/.test(result.data)) {
            notice.textContent = "Scan an OakGate invitation.";
            return;
          }
          input.value = result.data;
          notice.textContent = "Invitation scanned. Choose a duration and request access.";
          return;
        }
        await new Promise(resolve => setTimeout(resolve, 200));
      }
    } catch {
      if (run !== attempt) return;
      stop();
      notice.textContent = "Camera scanning unavailable. Paste the private invitation below.";
    }
  };
})();
