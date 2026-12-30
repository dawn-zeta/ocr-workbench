function escapeXml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')
}

export function makePlaceholderSvg(label: string, filename: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="420" viewBox="0 0 640 420">
  <rect width="640" height="420" fill="#eef2f8"/>
  <rect x="90" y="56" width="460" height="308" rx="16" fill="#ffffff" stroke="#d7e0ee" stroke-width="2"/>
  <rect x="286" y="110" width="68" height="52" rx="8" fill="none" stroke="#8fa3c4" stroke-width="4"/>
  <circle cx="305" cy="128" r="6" fill="#8fa3c4"/>
  <path d="M296 154 L318 134 L334 150 L342 143 L346 154 Z" fill="#8fa3c4"/>
  <text x="320" y="212" font-size="22" font-weight="700" fill="#2a3750" text-anchor="middle">${escapeXml(label)}</text>
  <text x="320" y="248" font-size="15" fill="#65728a" text-anchor="middle">${escapeXml(filename)}</text>
  <text x="320" y="282" font-size="13" fill="#98a3b5" text-anchor="middle">暂无原图文件（数据库中未保存原图）</text>
</svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}
