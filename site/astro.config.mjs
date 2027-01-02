// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import mermaid from 'astro-mermaid';
import starlightLinksValidator from 'starlight-links-validator';

// GitHub Pages project site: https://kzarzycki.github.io/agent-skills/
export default defineConfig({
  site: 'https://kzarzycki.github.io',
  base: '/agent-skills',
  integrations: [
    mermaid({ theme: 'default', autoTheme: true }),
    starlight({
      plugins: [starlightLinksValidator()],
      title: 'Agentic Delivery',
      description: 'Ship changes with coding agents, one layer at a time.',
      social: [
        { icon: 'github', label: 'GitHub', href: 'https://github.com/kzarzycki/agent-skills' },
      ],
      editLink: {
        baseUrl: 'https://github.com/kzarzycki/agent-skills/edit/main/site/',
      },
      customCss: ['./src/styles/custom.css'],
      sidebar: [
        { label: 'Start here', items: ['quickstart'] },
        {
          label: 'Adopt step by step',
          items: [
            'adopt',
            'adopt/step-0-skills',
            'adopt/step-1-gatekeeper',
            'adopt/step-2-loop',
            'adopt/step-3-fleet',
          ],
        },
        {
          label: 'How it works',
          items: [
            'how-it-works',
            'how-it-works/lifecycle',
            'how-it-works/verification',
            'how-it-works/approvals-and-risk',
            'how-it-works/bot-lanes',
          ],
        },
        { label: 'Reference', items: ['reference/config', 'reference/commands'] },
        { label: 'Naming', items: ['naming'] },
      ],
    }),
  ],
});
