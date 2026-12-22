(() => {
    const doc = window.parent.document;
    if (doc.documentElement.lang === "zh-CN" && doc.defaultView.memoryChineseLabels) {
        return;
    }
    doc.documentElement.lang = "zh-CN";
    doc.defaultView.memoryChineseLabels = true;
    const labels = new Map([
        ["Drag and drop file here", "将词库文件拖到这里"],
        ["Drag and drop files here", "将词库文件拖到这里"],
        ["Drag and drop file", "将词库文件拖到这里"],
        ["Browse files", "选择文件"],
        ["Press Enter to submit form", "按回车提交表单"],
        ["Press Enter to apply", "按回车确认"],
        ["Choose an option", "请选择"],
        ["Select an option", "请选择"],
        ["No results", "没有匹配项"],
        ["No results found", "没有匹配项"],
        ["Clear value", "清除选项"],
        ["Show password", "显示访问密钥"],
        ["Hide password", "隐藏访问密钥"],
        ["Upload files", "上传文件"],
        ["Upload file", "上传文件"],
        ["Remove file", "移除文件"],
        ["Increment", "增加"],
        ["Decrement", "减少"],
        ["Collapse sidebar", "收起侧栏"],
        ["Expand sidebar", "展开侧栏"],
        ["Fullscreen", "全屏"],
        ["Exit fullscreen", "退出全屏"],
        ["Download as CSV", "下载表格"],
        ["Search", "搜索"],
        ["Stop", "停止"],
        ["Running...", "运行中…"],
        ["Please wait...", "请稍候…"],
        ["• CSV", "，格式为 .csv"],
        ["Rerun", "重新运行"],
        ["Settings", "显示设置"],
        ["Print", "打印"],
        ["Theme", "主题"],
        ["Light", "浅色"],
        ["Dark", "深色"],
        ["System", "跟随系统"],
        ["Wide mode", "宽屏模式"],
        ["Close", "关闭"],
        ["Clear cache", "清除缓存"],
        ["Record a screencast", "录制屏幕"],
        ["View fullscreen", "全屏查看"],
        ["Exit full screen", "退出全屏"],
    ]);

    function translated(value) {
        const text = value.trim();
        if (labels.has(text)) {
            return labels.get(text);
        }
        const limit = text.match(/^Limit\s+([\d.]+\s*[KMG]B)\s+per file(?:\s*[•·]\s*(.*))?$/i);
        if (limit) {
            return "单个文件不超过 " + limit[1] + (limit[2] ? "，词库表格格式：" + limit[2] : "");
        }
        if (/^File must be\b/i.test(text)) {
            return "文件格式或大小不符合要求，请选择符合限制的词库表格。";
        }
        return value;
    }

    const textScope = [
        '[data-testid="stFileUploaderDropzone"]',
        '[data-testid="stFileUploaderFileError"]',
        '[data-testid="InputInstructions"]',
        '[data-testid="stInputInstructions"]',
        '[data-testid="stStatusWidget"]',
        '[data-baseweb="select"]',
        '[role="tooltip"]', '[role="menu"]', '[role="dialog"]',
        '[data-testid="stTooltipContent"]'
    ].join(",");
    const attributes = ["aria-label", "title", "placeholder"];
    const attributeSelector = attributes.map((item) => "[" + item + "]").join(",");
    const pending = new Set();
    let scheduled = false;

    function translateElement(root) {
        if (!root.isConnected) {
            return;
        }
        for (const element of [root, ...root.querySelectorAll(attributeSelector)]) {
            for (const attribute of attributes) {
                const old = element.getAttribute(attribute);
                if (old) {
                    const next = translated(old);
                    if (next !== old) element.setAttribute(attribute, next);
                }
            }
        }
        const scopes = [...root.querySelectorAll(textScope)];
        if (root.closest(textScope)) scopes.push(root);
        for (const scope of scopes) {
            const walker = doc.createTreeWalker(scope, 4);
            for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                const uploader = node.parentElement?.closest('[data-testid="stFileUploaderDropzone"]');
                const fragment = node.data;
                const next = uploader && (fragment === " here" || fragment === "s")
                    ? "" : translated(fragment);
                if (next !== fragment) node.data = next;
            }
        }
    }

    function queue(node) {
        const element = node.nodeType === 1 ? node : node.parentElement;
        if (element) pending.add(element);
        if (!scheduled) {
            scheduled = true;
            doc.defaultView.requestAnimationFrame(() => {
                scheduled = false;
                const batch = [...pending];
                pending.clear();
                batch.forEach(translateElement);
            });
        }
    }

    const observer = new doc.defaultView.MutationObserver((changes) => {
        for (const change of changes) {
            if (change.type !== "childList") queue(change.target);
            for (const node of change.addedNodes) queue(node);
        }
    });
    observer.observe(doc.body, {subtree: true, childList: true, characterData: true,
        attributes: true, attributeFilter: attributes});
    translateElement(doc.body);
})();

