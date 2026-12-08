import js from '@eslint/js'
import { defineConfig, globalIgnores } from 'eslint/config'
import jsxA11y from 'eslint-plugin-jsx-a11y'
import importPlugin from 'eslint-plugin-import'
import hooks from 'eslint-plugin-react-hooks'
import refresh from 'eslint-plugin-react-refresh'
import globals from 'globals'
import tseslint from 'typescript-eslint'

export default defineConfig(
  globalIgnores(['dist/', 'coverage/']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      jsxA11y.flatConfigs.recommended,
    ],
    languageOptions: { globals: globals.browser },
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    plugins: {
      'react-hooks': hooks,
      'react-refresh': refresh,
      import: importPlugin,
    },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      // A cycle between feature modules is a design smell that type-checking
      // cannot see; fail the build instead of discovering it at runtime.
      'import/no-cycle': ['error', { maxDepth: 6 }],
      // `as` is allowed, but not on object literals where it hides a mismatch.
      '@typescript-eslint/consistent-type-assertions': [
        'error',
        { assertionStyle: 'as', objectLiteralTypeAssertions: 'never' },
      ],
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
    // The entry point mounts the app, and TanStack Router owns refresh for
    // route modules.
    files: ['src/main.tsx', 'src/routes/**/*.tsx', 'src/components/layout/AppShell.tsx'],
    rules: { 'react-refresh/only-export-components': 'off' },
  }
)
