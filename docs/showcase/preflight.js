// The first two states mirror core.review_architecture.example() in preview.20.
// The third is a separate teaching example, not an automated rewrite.
(() => {
  const fragment = location.hash.slice(1);
  if (["blocks", "flow", "source", "pass", "review"].includes(fragment)) {
    location.replace((document.documentElement.lang === "en" ? "../" : "./") + "classic.html#" + fragment);
    return;
  }
  const order = "from billing.prices import total\n\nDEFAULT_QUANTITY = 1\n";
  const body = "def total(price, quantity=DEFAULT_QUANTITY):\n    return price * quantity\n";
  const samples = {
    before: {
      checkout: order,
      billing: "def total(price, quantity=1):\n    return price * quantity\n",
    },
    candidate: {
      checkout: order,
      billing: "from checkout.order import DEFAULT_QUANTITY\n\n\n" + body,
    },
    alternative: {
      checkout: "from billing.prices import DEFAULT_QUANTITY, total\n",
      billing: "DEFAULT_QUANTITY = 1\n\n\n" + body,
    },
  };
  const t = (cn, en) => document.documentElement.lang === "en" ? en : cn;
  const copy = {
    before: {
      title: t("只有单向依赖", "One-way dependency"),
      summary: t("订单 → 计价", "Checkout → Billing"),
      reason: t("订单模块导入计价函数 total。两个文件各自写了一次默认数量 1。", "Checkout imports total from billing. Both files specify the same default quantity of 1."),
      billing: t("L1 · 计价函数的默认数量是 1。", "L1 · The default quantity is 1."),
      checkout: t("L1 · 订单依赖计价，默认数量另见第 3 行。", "L1 · Checkout imports total. It also defines the quantity on line 3."),
    },
    candidate: {
      title: t("发现循环依赖", "Import cycle detected"),
      summary: t("文件循环 · 模块互依 · 1 条规则违规", "File cycle · Module cycle · 1 rule violation"),
      reason: t("订单本来就依赖计价。为复用一个默认值，计价又从订单导入常量，违反了示例中「计价不能导入订单」的规则。", "Checkout already depends on billing. Importing the default quantity back from checkout closes the cycle and violates the example rule against that import."),
      billing: t("L1 · 新增反向导入。点 checkout 看另一端。", "L1 · New reverse import. Select checkout to see the other side."),
      checkout: t("L1 · 已有的导入。点 billing 比较新增的反向依赖。", "L1 · Existing import. Select billing to inspect the reverse dependency."),
    },
    alternative: {
      title: t("消除这条回路", "Break this cycle"),
      summary: t("订单 → 计价", "Checkout → Billing"),
      reason: t("如果默认数量由计价模块负责，可以把常量和函数放在一起，让订单从同一处导入二者。实际改动还需核对其他调用方并运行测试。", "If billing owns the default, keep it next to total and let checkout import both. Check the other callers and run tests before making this change."),
      billing: t("L1 · 默认值定义在计价模块内。", "L1 · The default now lives in billing."),
      checkout: t("L1 · 常量和函数都来自计价模块。", "L1 · Both names now come from billing."),
    },
  };
  const id = name => document.getElementById(name);
  const buttons = selector => document.querySelectorAll(selector);
  const stage = document.querySelector(".interactive");
  const locale = id("locale").getAttribute("href");
  let version;
  function inspect(file) {
    for (const button of buttons("button[data-file]")) {
      button.setAttribute("aria-pressed", String(button.dataset.file === file));
    }
    id("file-path").textContent = file === "checkout" ? "checkout/order.py" : "billing/prices.py";
    const code = id("snippet");
    code.replaceChildren();
    const lines = samples[version][file].trimEnd().split("\n");
    lines.forEach((line, index) => {
      const row = document.createElement("span");
      row.className = "row";
      const marker = document.createElement("span");
      marker.textContent = index + 1;
      marker.setAttribute("aria-hidden", "true");
      row.append(marker, document.createTextNode(line || " "));
      code.append(row);
    });
    id("evidence").textContent = copy[version][file];
    stage.dataset.file = file;
  }
  function display(state) {
    version = Object.prototype.hasOwnProperty.call(samples, state) ? state : "candidate";
    for (const button of buttons("button[data-state]")) {
      button.setAttribute("aria-pressed", String(button.dataset.state === version));
    }
    id("locale").href = locale + "#" + version;
    id("reverse").hidden = version !== "candidate";
    id("outward").firstChild.nodeValue = version === "alternative" ? t("两项导入", "2 names") : "total";
    stage.dataset.state = version;
    const message = copy[version];
    id("summary").textContent = message.summary;
    id("finding").textContent = message.title;
    id("reason").textContent = message.reason;
    inspect("billing");
  }
  for (const button of buttons("button[data-state]")) {
    button.addEventListener("click", () => {
      display(button.dataset.state);
      // Updating an in-page fragment must not move the reader away from the demo.
      history.replaceState(null, "", "#" + version);
    });
  }
  for (const button of buttons("button[data-file], button[data-inspect]")) {
    button.addEventListener("click", () => inspect(button.dataset.file || button.dataset.inspect));
  }
  window.addEventListener("hashchange", () => {
    const next = location.hash.slice(1);
    if (Object.prototype.hasOwnProperty.call(samples, next)) display(next);
  });
  display(fragment);
  stage.hidden = false;
})();
