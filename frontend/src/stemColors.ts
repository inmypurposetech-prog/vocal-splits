const STEM_COLORS: Record<string, string> = {
  vocals: '#e9a319',
  no_vocals: '#8fbfb0',
  drums: '#e07058',
  bass: '#6ea8d9',
  other: '#c9a0dc',
  guitar: '#d4a574',
  piano: '#9ad0c0',
}

export function stemColor(name: string): string {
  return STEM_COLORS[name] ?? '#8fbfb0'
}
