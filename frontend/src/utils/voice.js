// Free, browser-native Web Speech API helpers (STT + TTS) — zero external API keys required.

export function getSpeechRecognition() {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition || window.webkitSpeechRecognition || null
}

export function isTtsSupported() {
  return typeof window !== 'undefined' && 'speechSynthesis' in window && typeof window.SpeechSynthesisUtterance !== 'undefined'
}

/**
 * Convert grounded Markdown replies into calm, natural spoken text
 * (removes raw citation brackets, markdown symbols, URLs, and HTML tags).
 */
export function toSpeakableText(markdown = '') {
  return String(markdown)
    .replace(/<[^>]+>/g, ' ')
    .replace(/\[DE-SCP:[^\]]+\]/gi, '')
    .replace(/\[DE-CENTERS\]/gi, '')
    .replace(/\[PMID:\s*\d+\]/gi, '')
    .replace(/\[FDA:\s*[^\]]+\]/gi, '')
    .replace(/\[(?:NCT\d{8})\]/gi, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/^>\s*/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '. ')
    .replace(/[*_`~]/g, '')
    .replace(/\s*·\s*/g, ', ')
    .replace(/\s*\|\s*/g, ', ')
    .replace(/\s{2,}/g, ' ')
    .replace(/\.\s*\./g, '.')
    .trim()
}

function pickPreferredVoice() {
  if (!isTtsSupported()) return null
  const voices = window.speechSynthesis.getVoices() || []
  if (!voices.length) return null
  const preferredNames = [
    'Samantha',
    'Ava',
    'Allison',
    'Google US English',
    'Microsoft Aria',
    'Microsoft Jenny',
  ]
  for (const name of preferredNames) {
    const match = voices.find((v) => v.name.includes(name) && v.lang.startsWith('en'))
    if (match) return match
  }
  return voices.find((v) => v.lang === 'en-US') || voices.find((v) => v.lang.startsWith('en')) || voices[0]
}

export function stopSpeaking() {
  if (!isTtsSupported()) return
  try {
    window.speechSynthesis.cancel()
  } catch {
    // ignore synthesis cancellation errors
  }
}

export function speakText(text, { onStart, onEnd, onError } = {}) {
  if (!isTtsSupported()) {
    onError?.('Read-aloud is not supported in this browser.')
    return false
  }
  const clean = toSpeakableText(text)
  if (!clean) {
    onEnd?.()
    return false
  }
  stopSpeaking()
  const utterance = new window.SpeechSynthesisUtterance(clean)
  utterance.lang = 'en-US'
  utterance.rate = 0.98
  utterance.pitch = 1.0
  const voice = pickPreferredVoice()
  if (voice) utterance.voice = voice
  utterance.onstart = () => onStart?.()
  utterance.onend = () => onEnd?.()
  utterance.onerror = (e) => {
    if (e.error !== 'interrupted' && e.error !== 'canceled') {
      onError?.('Could not read the answer aloud.')
    }
    onEnd?.()
  }
  window.speechSynthesis.speak(utterance)
  return true
}
