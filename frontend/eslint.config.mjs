import js from '@eslint/js'
import { defineConfig, globalIgnores } from 'eslint/config'
import hooks from 'eslint-plugin-react-hooks'
import refresh from 'eslint-plugin-react-refresh'
import globals from 'globals'
import tseslint from 'typescript-eslint'

export default defineConfig(
  globalIgnores(['dist/', 'coverage/']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, tseslint.configs.recommended],
    languageOptions: { globals: globals.browser },
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    plugins: { 'react-hooks': hooks, 'react-refresh': refresh },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
    },
  },
  {
    // One way to export a module keeps search and refactors predictable, and a
    // named export cannot drift from its filename (rule 47). Route modules are
    // the exception: TanStack Router owns their shape.
    files: ['src/components/**/*.{ts,tsx}', 'src/routes/**/*.tsx'],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: 'ExportDefaultDeclaration',
          message: 'Use a named export; only route modules may default-export.',
        },
      ],
    },
  },
  {
    // The entry point mounts the app, and TanStack Router owns refresh for route modules.
    files: ['src/main.tsx', 'src/routes/**/*.tsx', 'src/components/layout/AppShell.tsx'],
    rules: { 'react-refresh/only-export-components': 'off' },
  }
)
