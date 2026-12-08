/**
 * Smart Arabic kashida (`\u0640` ـ) & upper-head/forehead Y placement for the `behind_subject` layer.
 * Use ONLY for behind-subject Arabic display words; keep bottom captions (`public/captions.json`) plain.
 */

export const KASHIDA = "\u0640";
export const NON_LEFT_CONNECTING_LETTERS = new Set([
  "ا", "أ", "إ", "آ", "د", "ذ", "ر", "ز", "و", "ؤ", "ء", "ة", "ى", "ٱ", "ـ",
]);
export const DUAL_JOINING_ARABIC_LETTERS = new Set([
  "ب", "ت", "ث", "ج", "ح", "خ", "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ", "ف", "ق", "ك", "ل", "م", "ن", "ه", "ي", "ئ",
]);
const RIGHT_JOINING_ARABIC_LETTERS = new Set([
  ...DUAL_JOINING_ARABIC_LETTERS,
  "ا", "أ", "إ", "آ", "د", "ذ", "ر", "ز", "و", "ؤ", "ة", "ى", "ٱ",
]);
const ALEF_LIGATURE_TARGETS = new Set(["ا", "أ", "إ", "آ", "ٱ"]);
const DIACRITIC_RE = /^[\u064b-\u065f\u0670]$/;

export const BEHIND_SUBJECT_DEFAULT_Y_RATIO = 0.18;

function splitClusters(token: string): Array<[string, string]> {
  const clusters: Array<[string, string]> = [];
  for (const ch of token) {
    if (DIACRITIC_RE.test(ch) && clusters.length > 0) {
      const last = clusters[clusters.length - 1];
      last[1] += ch;
    } else {
      clusters.push([ch, ch]);
    }
  }
  return clusters;
}

function stretchArabicToken(token: string, kashidaCount?: number, minLetters = 2, maxLetters = 10): string {
  if (!token || token.includes(KASHIDA)) {
    return token;
  }
  const clusters = splitClusters(token);
  const arabicIndices: number[] = [];
  clusters.forEach(([base], idx) => {
    if (DUAL_JOINING_ARABIC_LETTERS.has(base) || NON_LEFT_CONNECTING_LETTERS.has(base)) {
      arabicIndices.push(idx);
    }
  });
  const letterCount = arabicIndices.length;
  if (letterCount < minLetters || letterCount > maxLetters) {
    return token;
  }

  const validJoins: number[] = [];
  for (let idx = 0; idx < clusters.length - 1; idx++) {
    const leftBase = clusters[idx][0];
    const rightBase = clusters[idx + 1][0];
    if (NON_LEFT_CONNECTING_LETTERS.has(leftBase)) continue;
    if (!DUAL_JOINING_ARABIC_LETTERS.has(leftBase)) continue;
    if (!RIGHT_JOINING_ARABIC_LETTERS.has(rightBase)) continue;
    if (leftBase === "ل" && ALEF_LIGATURE_TARGETS.has(rightBase)) continue;
    validJoins.push(idx);
  }
  if (validJoins.length === 0) {
    return token;
  }

  const mid = (arabicIndices[0] + arabicIndices[arabicIndices.length - 1]) / 2;
  let bestIdx = validJoins[0];
  let bestDist = Math.abs(bestIdx + 0.5 - mid);
  for (const candidate of validJoins) {
    const dist = Math.abs(candidate + 0.5 - mid);
    if (dist < bestDist) {
      bestDist = dist;
      bestIdx = candidate;
    }
  }

  const count = kashidaCount ?? (letterCount <= 3 ? 2 : 3);
  const parts = clusters.map(([, chunk]) => chunk);
  parts[bestIdx] = parts[bestIdx] + KASHIDA.repeat(Math.max(1, count));
  return parts.join("");
}

export function applyBehindSubjectKashida(
  text: string,
  options?: {kashidaCount?: number; minLetters?: number; maxLetters?: number},
): string {
  if (!text) return text;
  const kashidaCount = options?.kashidaCount;
  const minLetters = options?.minLetters ?? 2;
  const maxLetters = options?.maxLetters ?? 10;
  return text
    .split(/(\s+)/)
    .map((part) => (part.trim() ? stretchArabicToken(part, kashidaCount, minLetters, maxLetters) : part))
    .join("");
}

export function behindSubjectYLayout(
  text: string,
  frameHeight = 1920,
  options?: {kashidaCount?: number; headTopRatio?: number},
): {text: string; yRatio: number; yPx: number; topPercent: string} {
  const stretched = applyBehindSubjectKashida(text, {kashidaCount: options?.kashidaCount});
  const rawRatio = options?.headTopRatio !== undefined ? options.headTopRatio - 0.04 : BEHIND_SUBJECT_DEFAULT_Y_RATIO;
  const yRatio = Math.max(0.12, Math.min(0.28, rawRatio));
  return {
    text: stretched,
    yRatio,
    yPx: Math.round(yRatio * frameHeight),
    topPercent: `${Math.round(yRatio * 1000) / 10}%`,
  };
}
