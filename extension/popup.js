let detectedCookieStr = "";
let detectedBaseUrl = "";

async function detectNeteaseCookie() {
  const cookies = await chrome.cookies.getAll({ url: "https://music.163.com" });
  const musicU = cookies.find((c) => c.name === "MUSIC_U" && c.value);
  const csrf = cookies.find((c) => c.name === "__csrf" && c.value);
  if (!musicU) return "";
  const parts = [`MUSIC_U=${musicU.value}`];
  if (csrf) parts.push(`__csrf=${csrf.value}`);
  return parts.join("; ");
}

async function detectLocalServer() {
  for (let port = 8765; port <= 8775; port++) {
    const base = `http://127.0.0.1:${port}`;
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 500);
      const res = await fetch(`${base}/api/ping`, { signal: ctrl.signal });
      clearTimeout(timer);
      if (res.ok) {
        const data = await res.json();
        if (data && data.app === "netease-playlist-organizer") {
          return base;
        }
      }
    } catch (_) {}
  }
  return "";
}

async function init() {
  const neEl = document.getElementById("neteaseStatus");
  const loEl = document.getElementById("localStatus");
  const syncBtn = document.getElementById("syncLoginBtn");
  const openNeBtn = document.getElementById("openNeteaseBtn");
  const copyBtn = document.getElementById("copyCookieBtn");
  const msgEl = document.getElementById("msg");

  const [cookieStr, baseUrl] = await Promise.all([
    detectNeteaseCookie(),
    detectLocalServer(),
  ]);
  detectedCookieStr = cookieStr;
  detectedBaseUrl = baseUrl;

  if (cookieStr) {
    neEl.textContent = "已登录";
    neEl.className = "status ok";
    copyBtn.style.display = "block";
  } else {
    neEl.textContent = "未登录";
    neEl.className = "status warn";
    openNeBtn.style.display = "block";
  }

  if (baseUrl) {
    loEl.textContent = baseUrl.replace("http://", "");
    loEl.className = "status ok";
  } else {
    loEl.textContent = "未启动";
    loEl.className = "status warn";
    msgEl.textContent = "请先双击启动本地整理程序（start.bat / .exe / start.sh）。";
  }

  if (cookieStr && baseUrl) {
    syncBtn.disabled = false;
  }

  openNeBtn.onclick = () => {
    chrome.tabs.create({ url: "https://music.163.com/" });
  };

  copyBtn.onclick = async () => {
    try {
      await navigator.clipboard.writeText(detectedCookieStr);
      msgEl.textContent = "已复制登录凭证，可直接粘贴到控制台登录框。";
    } catch (e) {
      msgEl.textContent = "复制失败：" + e.message;
    }
  };

  syncBtn.onclick = async () => {
    syncBtn.disabled = true;
    msgEl.textContent = "正在同步登录态到本地控制台...";
    try {
      const res = await fetch(`${detectedBaseUrl}/api/netease/cookie_login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cookie: detectedCookieStr }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "登录验证失败");
      const nick = (data.account && data.account.nickname) || "";
      msgEl.textContent = `登录成功（${nick}），正在打开控制台...`;
      chrome.tabs.create({ url: `${detectedBaseUrl}/` });
    } catch (e) {
      msgEl.textContent = "同步失败：" + e.message;
      syncBtn.disabled = false;
    }
  };
}

init();
