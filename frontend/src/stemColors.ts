const STEM_COLORS: Record<string, string> = {
  vocals: '#e9a319',
  no_vocals: '#8fbfb0',
  drums: '#e07058',
  bass: '#6ea8d9',
  other: '#c9a0dc',
  guitar: '#d4a574',
  piano: '#9ad0c0',
  lead_vocal: '#e9a319',
  soprano: '#f0c36a',
  alto: '#8fbfb0',
  tenor: '#d4a574',
  vocal_percussion: '#e07058',
}

export function stemColor(name: string): string {
  return STEM_COLORS[name] ?? '#8fbfb0'
}
