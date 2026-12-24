function toggleMenu() {
  const nav = document.querySelector(".nav");
  if (nav) nav.classList.toggle("show");
}

function previewImage(event) {
  const file = event.target.files && event.target.files[0];
  const preview = document.getElementById("image-preview");
  if (!file || !preview) return;
  preview.src = URL.createObjectURL(file);
  preview.hidden = false;
}

function getLocation() {
  const output = document.getElementById("location-result");
  if (!navigator.geolocation) {
    output.textContent = "Geolocation is not supported by this browser. Please enter your location manually.";
    return;
  }
  output.textContent = "Requesting location permission…";
  navigator.geolocation.getCurrentPosition(
    position => {
      output.textContent = `Coordinates: ${position.coords.latitude.toFixed(5)}, ${position.coords.longitude.toFixed(5)} (not saved)`;
    },
    () => {
      output.textContent = "Could not access location. Check browser permission or enter it manually.";
    },
    { enableHighAccuracy: false, timeout: 10000 }
  );
}

function showManualLocation() {
  const value = document.getElementById("manual-location").value.trim();
  document.getElementById("location-result").textContent = value
    ? `Entered location: ${value} (not saved)`
    : "Please enter a location first.";
}
