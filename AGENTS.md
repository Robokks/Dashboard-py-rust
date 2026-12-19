# Engineering guidelines

Follow docs/UI_UX.md and the owner's existing requirements first. Separate login page, exactly three operator tabs, independent tool windows. Use offline assets and semantic industrial status colors, consistent icons, clear numeric units, keyboard focus, responsive layout and restrained motion. No generic admin-template design, mock data, dashboard designer or unrequested features. Keep backend and UI modular; test actual simulator workflows, security and GUI. Screenshot review precedes explicit EXE packaging.

UI/UX Pro Max is pinned at tools/ui-ux-pro-max-skill; initialize with git submodule update --init. Read .claude/skills/ui-ux-pro-max/SKILL.md within that submodule and use its guidance for UI work. Do not bundle the skill in the operator EXE.
