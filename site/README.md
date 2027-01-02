# Docs site

Starlight (Astro) site, published to GitHub Pages by `.github/workflows/docs-pages.yml`.

```bash
cd site
npm ci
npm run dev       # http://localhost:4321/agent-skills/
npm run build     # static bundle in dist/; fails on a broken internal link
```

Pages are Markdown in `src/content/docs/`. Diagrams are fenced `mermaid` blocks.
The site name is a placeholder; see `src/content/docs/naming.mdx`.
