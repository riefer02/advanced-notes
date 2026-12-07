export function SearchSnippet({ text }: { text: string }) {
  // Search inserts literal mark delimiters. React escapes everything between them.
  return text
    .split(/<\/?mark>/)
    .map((part, index) => (index % 2 === 1 ? <mark key={index}>{part}</mark> : part))
}
