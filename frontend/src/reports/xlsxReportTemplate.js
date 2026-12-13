import { buildReportModel } from './reportMapper.js';

/**
 * Escapes XML special characters for OOXML cell strings.
 */
function escapeXml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

/**
 * Converts 0-based column index to Excel column letters (0 -> A, 25 -> Z, 26 -> AA).
 */
function colIndexToLetter(index) {
  let n = index;
  let letter = '';
  while (n >= 0) {
    letter = String.fromCharCode((n % 26) + 65) + letter;
    n = Math.floor(n / 26) - 1;
  }
  return letter;
}

/**
 * Builds the 5 canonical worksheets required by Day 13 for a single-store XLSX report.
 */
export function buildXlsxWorkbookData(profile, generatedAt = new Date().toISOString()) {
  const model = buildReportModel(profile, generatedAt);

  // Sheet 1: Overview & Scan Scope
  const overviewRows = [
    ['E-Commerce Store Research Tool — Single-Store Report Prototype (.xlsx)'],
    ['Report Generation Date', model.generatedAt],
    ['Data Source Classification', model.isMock ? 'Frontend Mock Fixture (Not Live Crawl)' : 'Backend Extraction Payload'],
    ['Store Name', model.storeName],
    ['Website URL', model.websiteUrl],
    ['Overall Research Status', model.overallStatus],
    ['Records Analyzed', model.storeProfile.recordsAnalyzed],
    [],
    ['Store Profile Basics', 'Value', 'Status'],
    ['About Store', model.storeProfile.about, model.storeProfile.about === 'Not observed' ? 'Not observed' : 'Found'],
    ['Store Category', model.storeProfile.category, model.storeProfile.categoryStatus],
    ['Country / Region', model.storeProfile.country, model.storeProfile.countryStatus],
    ['Public Contact Email', model.contacts.email, model.contacts.email === 'Not observed' ? 'Not observed' : 'Found'],
    ['Public Contact Phone', model.contacts.phone, model.contacts.phone === 'Not observed' ? 'Not observed' : 'Found'],
    ['Social Links', model.contacts.socialLinks.length > 0 ? model.contacts.socialLinks.join(' | ') : 'Not observed', model.contacts.socialLinks.length > 0 ? 'Found' : 'Not observed'],
    [],
    ['Scan Scope & Bounded Pages', 'Value'],
    ['Pages Scanned', `${model.scanScope.pagesScannedCount} / ${model.scanScope.maxPages}`],
    ['Observation Window', model.scanScope.observationWindow],
    ['Scope Note', model.scanScope.scopeNote],
    [],
    ['Scanned Page URL', 'Page Type', 'Status', 'Observed At'],
    ...(model.scanScope.pages.length > 0
      ? model.scanScope.pages.map((p) => [p.url, p.pageType, p.status, p.observedAt])
      : [['No page-level scope records attached', '—', 'Not observed', '—']]),
  ];

  // Sheet 2: Products
  const productRows = [
    ['Product Title', 'Price', 'Original Price', 'Discount Price', 'Currency', 'Availability', 'Description', 'Product URL'],
    ...(model.products.length > 0
      ? model.products.map((p) => [
          p.title,
          p.price,
          p.originalPrice,
          p.discountPrice,
          p.currency,
          p.availability,
          p.description,
          p.url,
        ])
      : [['No products observed on scanned pages', '—', '—', '—', '—', 'Not observed', '—', '—']]),
  ];

  // Sheet 3: Technology & Marketing Signals
  const techRows = [
    ['Category', 'Signal / Tool', 'Status', 'Confidence', 'Qualification', 'Indicators / Evidence', 'Source URL'],
    ...model.techObservations.map((t) => [
      t.category,
      t.name,
      t.status,
      t.confidence,
      t.qualification,
      t.evidence,
      t.sourceUrl,
    ]),
  ];

  // Sheet 4: Score & Narrative
  const scoreRows = [
    ['Explainable Fit Score Summary', 'Value'],
    ['Deterministic Score', model.fitScore ? `${model.fitScore.score} / ${model.fitScore.maxScore}` : 'Pending / Unavailable'],
    ['Score Rating', model.fitScore ? model.fitScore.rating : 'Unavailable'],
    ['Score Version', model.fitScore ? model.fitScore.version : 'Not specified'],
    ['Evidence Coverage', model.fitScore ? model.fitScore.coveragePct : 'Not observed'],
    ['Insufficient Data Reason', model.fitScore?.insufficientReason || 'N/A (Sufficient or Pending)'],
    [],
    ['Contributing Criteria', 'Points', 'Max Points', 'Status', 'Reason', 'Evidence Ref'],
    ...(model.fitScore?.contributing?.length > 0
      ? model.fitScore.contributing.map((c) => [
          c.label || c.criterion,
          c.points ?? '—',
          c.max_points ?? '—',
          c.status || 'Found',
          c.reason || '—',
          c.evidence_ref || '—',
        ])
      : [['No contributing criteria recorded', '—', '—', 'Not observed', '—', '—']]),
    [],
    ['Excluded Criteria', 'Status', 'Exclusion Reason'],
    ...(model.fitScore?.excluded?.length > 0
      ? model.fitScore.excluded.map((e) => [e.label || e.criterion, e.status || 'Not observed', e.reason || '—'])
      : [['No excluded criteria recorded', '—', '—']]),
    [],
    ['AI / Fallback Narrative', 'Value'],
    ['Narrative Mode', model.narrative ? model.narrative.modeLabel : 'Unavailable'],
    ['Model / Template', model.narrative ? model.narrative.modelUsed : 'Not specified'],
    ['Scope Note', model.narrative ? model.narrative.scopeNote : 'Based on scanned public pages.'],
    ['Summary', model.narrative ? model.narrative.summary : 'No backend narrative returned.'],
  ];

  // Sheet 5: Evidence & Limitations
  const evidenceRows = [
    ['Field Key', 'Observed Value', 'Status', 'Method', 'Confidence', 'Observed At', 'Source URL'],
    ...(model.evidenceRecords.length > 0
      ? model.evidenceRecords.map((ev) => [
          ev.field,
          ev.value,
          ev.status,
          ev.method,
          ev.confidence,
          ev.observedAt,
          ev.sourceUrl,
        ])
      : [['No evidence records attached', '—', 'Not observed', '—', '—', '—', '—']]),
    [],
    ['Scan Limitations & Status Caveats'],
    ...model.limitations.map((lim) => [lim]),
  ];

  return {
    model,
    sheets: [
      { name: 'Overview & Scope', rows: overviewRows },
      { name: 'Products', rows: productRows },
      { name: 'Tech & Marketing', rows: techRows },
      { name: 'Score & Narrative', rows: scoreRows },
      { name: 'Evidence & Limitations', rows: evidenceRows },
    ],
  };
}

function buildWorksheetXml(rows) {
  const rowXml = rows
    .map((cells, rIdx) => {
      const rowNum = rIdx + 1;
      const cellXml = (cells || [])
        .map((cell, cIdx) => {
          const ref = `${colIndexToLetter(cIdx)}${rowNum}`;
          if (typeof cell === 'number' && Number.isFinite(cell)) {
            return `<c r="${ref}"><v>${cell}</v></c>`;
          }
          return `<c r="${ref}" t="inlineStr"><is><t>${escapeXml(cell)}</t></is></c>`;
        })
        .join('');
      return `<row r="${rowNum}">${cellXml}</row>`;
    })
    .join('');

  return (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    `<sheetData>${rowXml}</sheetData>` +
    '</worksheet>'
  );
}

// Precomputed CRC32 lookup table for uncompressed OOXML ZIP assembly
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i += 1) {
    let c = i;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c >>> 0;
  }
  return table;
})();

function crc32(bytes) {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i += 1) {
    crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

/**
 * Minimal pure-JS uncompressed (STORE) ZIP writer for genuine OOXML .xlsx packaging.
 */
function createZipUint8Array(files) {
  const encoder = new TextEncoder();
  const localChunks = [];
  const centralChunks = [];
  let offset = 0;

  files.forEach(({ path, content }) => {
    const nameBytes = encoder.encode(path);
    const dataBytes = encoder.encode(content);
    const fileCrc = crc32(dataBytes);

    // Local file header (30 bytes + filename)
    const localHeader = new ArrayBuffer(30 + nameBytes.length);
    const lv = new DataView(localHeader);
    lv.setUint32(0, 0x04034b50, true); // signature
    lv.setUint16(4, 20, true); // version needed
    lv.setUint16(6, 0x0800, true); // UTF-8 flag
    lv.setUint16(8, 0, true); // STORE compression (0)
    lv.setUint16(10, 0, true);
    lv.setUint16(12, 0, true);
    lv.setUint32(14, fileCrc, true);
    lv.setUint32(18, dataBytes.length, true);
    lv.setUint32(22, dataBytes.length, true);
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, 0, true);
    new Uint8Array(localHeader, 30).set(nameBytes);

    const localU8 = new Uint8Array(localHeader);
    localChunks.push(localU8, dataBytes);

    // Central directory header (46 bytes + filename)
    const centralHeader = new ArrayBuffer(46 + nameBytes.length);
    const cv = new DataView(centralHeader);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, 0, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, 0, true);
    cv.setUint32(16, fileCrc, true);
    cv.setUint32(20, dataBytes.length, true);
    cv.setUint32(24, dataBytes.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, 0, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset, true);
    new Uint8Array(centralHeader, 46).set(nameBytes);

    centralChunks.push(new Uint8Array(centralHeader));
    offset += localU8.length + dataBytes.length;
  });

  const centralSize = centralChunks.reduce((acc, c) => acc + c.length, 0);
  const eocd = new ArrayBuffer(22);
  const ev = new DataView(eocd);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, files.length, true);
  ev.setUint16(10, files.length, true);
  ev.setUint32(12, centralSize, true);
  ev.setUint32(16, offset, true);
  ev.setUint16(20, 0, true);

  const totalSize = offset + centralSize + 22;
  const output = new Uint8Array(totalSize);
  let pos = 0;
  localChunks.forEach((c) => {
    output.set(c, pos);
    pos += c.length;
  });
  centralChunks.forEach((c) => {
    output.set(c, pos);
    pos += c.length;
  });
  output.set(new Uint8Array(eocd), pos);
  return output;
}

/**
 * Generates an authentic multi-sheet OOXML .xlsx Blob for a single store profile.
 */
export function generateXlsxBlob(profile, generatedAt = new Date().toISOString()) {
  const { sheets } = buildXlsxWorkbookData(profile, generatedAt);

  const sheetOverrides = sheets
    .map(
      (_, idx) =>
        `<Override PartName="/xl/worksheets/sheet${idx + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`
    )
    .join('');

  const contentTypesXml =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
    sheetOverrides +
    '</Types>';

  const rootRelsXml =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>' +
    '</Relationships>';

  const workbookSheetsXml = sheets
    .map(
      (s, idx) =>
        `<sheet name="${escapeXml(s.name.substring(0, 31))}" sheetId="${idx + 1}" r:id="rId${idx + 1}"/>`
    )
    .join('');

  const workbookXml =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
    `<sheets>${workbookSheetsXml}</sheets>` +
    '</workbook>';

  const workbookRelsXml =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    sheets
      .map(
        (_, idx) =>
          `<Relationship Id="rId${idx + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${idx + 1}.xml"/>`
      )
      .join('') +
    '</Relationships>';

  const zipFiles = [
    { path: '[Content_Types].xml', content: contentTypesXml },
    { path: '_rels/.rels', content: rootRelsXml },
    { path: 'xl/workbook.xml', content: workbookXml },
    { path: 'xl/_rels/workbook.xml.rels', content: workbookRelsXml },
    ...sheets.map((s, idx) => ({
      path: `xl/worksheets/sheet${idx + 1}.xml`,
      content: buildWorksheetXml(s.rows),
    })),
  ];

  const zipBytes = createZipUint8Array(zipFiles);
  return new Blob([zipBytes], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  });
}

export function downloadXlsxTemplate(profile) {
  if (!profile) return null;
  const blob = generateXlsxBlob(profile);
  const storeIdentifier = profile.store?.name || profile.base_url || 'store';
  const filename = `${storeIdentifier.toLowerCase().replace(/[^a-z0-9]/g, '_')}_report_template.xlsx`;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}
