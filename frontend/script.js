const API = "https://tomato-live-drah.onrender.com";

let token = localStorage.getItem("tomato_token") || "";
let currentUser = JSON.parse(localStorage.getItem("tomato_user") || "null");
let authMode = "login";
let trackingController = null;
let orderCounter = Number(localStorage.getItem("tomato_order_count") || 0);

const $ = id => document.getElementById(id);

function showToast(message) {
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.add("show");
  setTimeout(() => toast.classList.remove("show"), 3000);
}

function showResult(id, data) {
  const box = $(id);
  box.innerHTML = "";

  const pre = document.createElement("pre");
  pre.textContent = typeof data === "string"
    ? data
    : JSON.stringify(data, null, 2);

  box.appendChild(pre);
}

function showPage(page) {
  document.querySelectorAll(".page").forEach(p => p.classList.add("hidden"));
  $(page).classList.remove("hidden");

  document.querySelectorAll(".nav").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.page === page);
  });

  const titles = {
    dashboard: "Dashboard",
    orders: "Orders",
    tracking: "Live Tracking",
    riders: "Rider Panel",
    support: "AI Support",
    operations: "Operations"
  };

  $("pageTitle").textContent = titles[page] || "Dashboard";
}

document.querySelectorAll(".nav").forEach(button => {
  button.addEventListener("click", () => showPage(button.dataset.page));
});

async function api(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {})
  };

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(API + path, {
    ...options,
    headers
  });

  const text = await response.text();
  let data;

  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = text;
  }

  if (!response.ok) {
    const message =
      data?.error?.message ||
      data?.detail ||
      data?.message ||
      `Request failed (${response.status})`;

    throw new Error(message);
  }

  return data;
}

// ---------------- BACKEND STATUS ----------------

async function checkBackend() {
  try {
    await api("/health");
    $("connectionText").textContent = "Backend Connected";
    $("backendStat").textContent = "Online";
  } catch (error) {
    $("connectionText").textContent = "Backend unavailable";
    $("backendStat").textContent = "Offline";
  }
}

// ---------------- AUTHENTICATION ----------------

function setAuthMode(mode) {
  authMode = mode;

  $("loginTab").classList.toggle("selected", mode === "login");
  $("registerTab").classList.toggle("selected", mode === "register");

  $("roleField").classList.toggle("hidden", mode !== "register");
  $("riderCapacityField").classList.toggle("hidden", mode !== "register");
  $("authLocationField").classList.toggle("hidden", mode !== "register");

  $("authSubmit").textContent = mode === "login" ? "Login" : "Create Account";
  $("authMessage").textContent = "";
}

$("authForm").addEventListener("submit", async event => {
  event.preventDefault();

  const email = $("authEmail").value.trim();
  const password = $("authPassword").value;

  const body = { email, password };

  if (authMode === "register") {
    body.role = $("authRole").value;
    body.capacity = Number($("authCapacity").value || 2);

    const locationText = $("authLocation").value.trim();

    if (locationText) {
      const [lat, lng] = locationText.split(",").map(Number);

      if (!Number.isFinite(lat) || !Number.isFinite(lng)) {
        $("authMessage").textContent = "Enter location as latitude, longitude.";
        return;
      }

      body.location = { lat, lng };
    }
  }

  const endpoint = authMode === "login"
    ? "/api/auth/login"
    : "/api/auth/register";

  try {
    $("authSubmit").disabled = true;
    $("authMessage").textContent = "Please wait...";

    const data = await api(endpoint, {
      method: "POST",
      body: JSON.stringify(body)
    });

    if (authMode === "register") {
      $("authMessage").textContent = "Account created. Please login.";
      setAuthMode("login");
      return;
    }

    const accessToken = data.access_token || data.token;

    if (!accessToken) {
      throw new Error("Login response did not contain an access token.");
    }

    token = accessToken;
    currentUser = {
      email,
      role: data.role || "user",
      id: data.id || data.user_id || data.sub || ""
    };

    localStorage.setItem("tomato_token", token);
    localStorage.setItem("tomato_user", JSON.stringify(currentUser));

    $("loginModal").classList.add("hidden");
    updateUserDisplay();
    showToast("Login successful!");
  } catch (error) {
    $("authMessage").textContent = error.message;
  } finally {
    $("authSubmit").disabled = false;
  }
});

function updateUserDisplay() {
  if (currentUser && token) {
    $("userInfo").textContent =
      `${currentUser.email} · ${currentUser.role}`;

    $("roleStat").textContent = currentUser.role;
  } else {
    $("userInfo").textContent = "Not logged in";
    $("roleStat").textContent = "Guest";
  }

  $("orderCount").textContent = orderCounter;
}

function logout() {
  token = "";
  currentUser = null;

  localStorage.removeItem("tomato_token");
  localStorage.removeItem("tomato_user");

  updateUserDisplay();
  $("loginModal").classList.remove("hidden");
  showToast("Logged out");
}

// ---------------- CREATE ORDER ----------------

$("orderForm").addEventListener("submit", async event => {
  event.preventDefault();

  const restaurant_id = $("restaurantId").value.trim();
  const total = Number($("orderTotal").value);

  if (!Number.isFinite(total) || total <= 0) {
    showToast("Enter a valid order amount.");
    return;
  }

  const body = { restaurant_id, total };

  const lat = $("dropLat").value;
  const lng = $("dropLng").value;

  if (lat !== "" && lng !== "") {
    body.dropoff = {
      lat: Number(lat),
      lng: Number(lng)
    };
  }

  try {
    const data = await api("/api/orders", {
      method: "POST",
      headers: {
        "Idempotency-Key": crypto.randomUUID()
      },
      body: JSON.stringify(body)
    });

    orderCounter++;
    localStorage.setItem("tomato_order_count", orderCounter);
    updateUserDisplay();

    showResult("orderResult", data);
    showToast("Order created successfully!");
  } catch (error) {
    showResult("orderResult", error.message);
  }
});

// ---------------- GET ORDER ----------------

$("getOrderForm").addEventListener("submit", async event => {
  event.preventDefault();

  const id = $("lookupOrderId").value.trim();

  try {
    const data = await api(`/api/orders/${encodeURIComponent(id)}`);
    showResult("orderResult", data);
  } catch (error) {
    showResult("orderResult", error.message);
  }
});

// ---------------- UPDATE ORDER STATUS ----------------

$("statusForm").addEventListener("submit", async event => {
  event.preventDefault();

  const id = $("statusOrderId").value.trim();
  const status = $("newStatus").value;

  try {
    const data = await api(
      `/api/orders/${encodeURIComponent(id)}/status`,
      {
        method: "POST",
        body: JSON.stringify({ status })
      }
    );

    showResult("orderResult", data);
    showToast("Order status updated!");
  } catch (error) {
    showResult("orderResult", error.message);
  }
});

// ---------------- LIVE TRACKING ----------------

$("trackForm").addEventListener("submit", async event => {
  event.preventDefault();

  stopTracking();

  const id = $("trackOrderId").value.trim();
  const controller = new AbortController();
  trackingController = controller;

  try {
    const response = await fetch(
      `${API}/api/orders/${encodeURIComponent(id)}/track`,
      {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "text/event-stream"
        },
        signal: controller.signal
      }
    );

    if (!response.ok) {
      const errorText = await response.text();
      throw new Error(errorText || `Tracking failed (${response.status})`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    showResult("trackingResult", "Connected. Waiting for live updates...");

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      const events = buffer.split("\n\n");
      buffer = events.pop() || "";

      for (const eventText of events) {
        const lines = eventText.split("\n");
        const dataLine = lines.find(line => line.startsWith("data:"));

        if (dataLine) {
          const content = dataLine.slice(5).trim();

          try {
            showResult("trackingResult", JSON.parse(content));
          } catch {
            showResult("trackingResult", content);
          }
        }
      }
    }

    showToast("Tracking stream ended.");
  } catch (error) {
    if (error.name !== "AbortError") {
      showResult("trackingResult", error.message);
    }
  }
});

function stopTracking() {
  if (trackingController) {
    trackingController.abort();
    trackingController = null;
  }
}

// ---------------- RIDER OFFERS ----------------

$("offersForm").addEventListener("submit", async event => {
  event.preventDefault();

  const id = $("riderId").value.trim();

  try {
    const data = await api(
      `/api/riders/${encodeURIComponent(id)}/offers`
    );

    const box = $("offersResult");
    box.innerHTML = "";

    const offers = data.offers || [];

    if (!offers.length) {
      box.textContent = "No offers available right now.";
      return;
    }

    offers.forEach(offer => {
      const card = document.createElement("div");
      card.className = "offer-card";

      const info = document.createElement("p");
      info.textContent = `Order: ${offer.order_id}`;

      const accept = document.createElement("button");
      accept.className = "primary";
      accept.textContent = "Accept Offer";

      accept.addEventListener("click", async () => {
        try {
          const result = await api(
            `/api/riders/${encodeURIComponent(id)}/offers/${encodeURIComponent(offer.offer_id)}/accept`,
            { method: "POST" }
          );

          showResult("offersResult", result);
          showToast("Offer accepted!");
        } catch (error) {
          showToast(error.message);
        }
      });

      card.append(info, accept);
      box.appendChild(card);
    });
  } catch (error) {
    showResult("offersResult", error.message);
  }
});

// ---------------- RIDER LOCATION ----------------

function getLocation() {
  if (!navigator.geolocation) {
    showToast("Geolocation is not supported.");
    return;
  }

  navigator.geolocation.getCurrentPosition(
    position => {
      $("riderLat").value = position.coords.latitude;
      $("riderLng").value = position.coords.longitude;
      showToast("Location detected!");
    },
    error => showToast(error.message),
    { enableHighAccuracy: true }
  );
}

$("locationForm").addEventListener("submit", async event => {
  event.preventDefault();

  const id = $("locationRiderId").value.trim();
  const lat = Number($("riderLat").value);
  const lng = Number($("riderLng").value);

  try {
    const data = await api(
      `/api/riders/${encodeURIComponent(id)}/location`,
      {
        method: "POST",
        body: JSON.stringify({ lat, lng })
      }
    );

    showToast("Rider location updated!");
    showResult("offersResult", data);
  } catch (error) {
    showToast(error.message);
  }
});

// ---------------- AI SUPPORT ----------------

$("supportForm").addEventListener("submit", async event => {
  event.preventDefault();

  const body = {
    question: $("supportQuestion").value.trim()
  };

  const orderId = $("supportOrderId").value.trim();

  if (orderId) body.order_id = orderId;

  try {
    const data = await api("/api/support/ask", {
      method: "POST",
      body: JSON.stringify(body)
    });

    showResult("supportResult", data);
  } catch (error) {
    showResult("supportResult", error.message);
  }
});

// ---------------- OPERATIONS ----------------

async function loadDelays() {
  try {
    const data = await api("/api/ops/delays");
    showResult("delaysResult", data);
  } catch (error) {
    showResult("delaysResult", error.message);
  }
}

// ---------------- START APP ----------------

async function startApp() {
  updateUserDisplay();
  await checkBackend();

  if (token) {
    $("loginModal").classList.add("hidden");
  } else {
    $("loginModal").classList.remove("hidden");
  }
}

startApp();