// Minimal, safe markdown -> HTML (escapes everything first). No dependencies.
(function () {
  const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function inline(s) {
    const codes = [];
    s = s.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return "\u0000" + (codes.length - 1) + "\u0000"; });
    s = esc(s);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noreferrer">$2</a>');
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/(^|\W)_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => "<code>" + esc(codes[+i]) + "</code>");
    return s;
  }

  function table(lines) {
    const row = l => l.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
    const head = row(lines[0]);
    let h = "<table><thead><tr>" + head.map(c => "<th>" + inline(c) + "</th>").join("") + "</tr></thead><tbody>";
    for (const l of lines.slice(2)) h += "<tr>" + row(l).map(c => "<td>" + inline(c) + "</td>").join("") + "</tr>";
    return h + "</tbody></table>";
  }

  window.renderMarkdown = function (src) {
    const lines = (src || "").replace(/\r\n/g, "\n").split("\n");
    let out = [], i = 0, para = [];
    const flush = () => { if (para.length) { out.push("<p>" + inline(para.join("\n")).replace(/\n/g, "<br>") + "</p>"); para = []; } };
    while (i < lines.length) {
      const l = lines[i];
      const fence = l.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)/);
      if (fence) {
        flush();
        const close = fence[1];
        const lang = fence[2] || "";
        const body = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith(close)) body.push(lines[i++]);
        i++;
        out.push('<div class="code"><div class="bar"><span>' + esc(lang || "code") +
          '</span><button data-copy>Copy</button></div><pre><code>' + esc(body.join("\n")) + "</code></pre></div>");
        continue;
      }
      if (/^\s*$/.test(l)) { flush(); i++; continue; }
      const h = l.match(/^(#{1,4})\s+(.*)/);
      if (h) { flush(); out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
      if (/^\s*(---|\*\*\*|___)\s*$/.test(l)) { flush(); out.push("<hr>"); i++; continue; }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
        flush();
        const t = [];
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) t.push(lines[i++]);
        out.push(table(t));
        continue;
      }
      if (/^\s*>/.test(l)) {
        flush();
        const q = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
        out.push("<blockquote>" + window.renderMarkdown(q.join("\n")) + "</blockquote>");
        continue;
      }
      const li = l.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
      if (li) {
        flush();
        const ordered = /\d/.test(li[2]);
        const items = [];
        while (i < lines.length) {
          const m = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
          if (m && !m[1] && /\d/.test(m[2]) !== ordered) break;        // a different kind of list starts
          if (m) { items.push(m[3]); i++; continue; }
          if (/^\s{2,}\S/.test(lines[i]) && items.length) { items[items.length - 1] += "\n" + lines[i].trim(); i++; continue; }
          if (!lines[i].trim() && /^\s*([-*+]|\d+[.)])\s/.test(lines[i + 1] || "")) { i++; continue; }   // loose list
          break;
        }
        const tag = ordered ? "ol" : "ul";
        out.push((ordered ? `<ol start="${parseInt(li[2], 10)}">` : "<ul>") + items.map(t => "<li>" + inline(t).replace(/\n/g, "<br>") + "</li>").join("") + `</${tag}>`);
        continue;
      }
      para.push(l);
      i++;
    }
    flush();
    return out.join("");
  };
})();
