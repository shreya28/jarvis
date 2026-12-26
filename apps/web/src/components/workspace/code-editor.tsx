"use client";

import { useMemo } from "react";
import CodeMirror, { EditorView, type Extension } from "@uiw/react-codemirror";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { python } from "@codemirror/lang-python";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";

function languageExtension(language: string): Extension[] {
  switch (language) {
    case "python":
      return [python()];
    case "javascript":
      return [javascript({ jsx: true })];
    case "typescript":
      return [javascript({ jsx: true, typescript: true })];
    case "html":
      return [html()];
    case "css":
      return [css()];
    case "json":
      return [json()];
    case "markdown":
      return [markdown()];
    default:
      return [];
  }
}

/** Follows the app's colour tokens so the editor matches light and dark themes. */
const jarvisTheme = EditorView.theme({
  "&": { backgroundColor: "var(--color-bg-elevated)", color: "var(--color-ink)", height: "100%", fontSize: "13.5px" },
  ".cm-content": { fontFamily: "var(--font-mono, ui-monospace, monospace)", caretColor: "var(--color-accent)" },
  ".cm-gutters": { backgroundColor: "var(--color-surface)", color: "var(--color-muted)", border: "none" },
  ".cm-activeLine": { backgroundColor: "color-mix(in oklab, var(--color-accent) 6%, transparent)" },
  ".cm-activeLineGutter": { backgroundColor: "transparent", color: "var(--color-ink-2)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground": {
    backgroundColor: "color-mix(in oklab, var(--color-accent) 22%, transparent)",
  },
  "&.cm-focused": { outline: "none" },
  ".cm-cursor": { borderLeftColor: "var(--color-accent)" },
});

/**
 * Syntax colours from the app's own tokens, which meet WCAG AA contrast in light and dark themes
 * (CodeMirror's default colours do not on the dark background).
 */
const jarvisHighlight = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.operatorKeyword, t.modifier, t.definitionKeyword, t.moduleKeyword], color: "var(--color-accent)" },
  { tag: [t.string, t.special(t.string), t.regexp], color: "var(--color-success)" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "var(--color-warning)" },
  { tag: [t.comment, t.lineComment, t.blockComment, t.docComment], color: "var(--color-muted)", fontStyle: "italic" },
  { tag: [t.function(t.variableName), t.function(t.definition(t.variableName)), t.className, t.typeName], color: "var(--color-ink)", fontWeight: "600" },
  { tag: [t.tagName, t.attributeName, t.propertyName], color: "var(--color-accent)" },
  { tag: [t.heading], color: "var(--color-ink)", fontWeight: "700" },
  { tag: [t.emphasis], fontStyle: "italic" },
  { tag: [t.strong], fontWeight: "700" },
  { tag: [t.link, t.url], color: "var(--color-accent)", textDecoration: "underline" },
  { tag: [t.variableName, t.punctuation, t.operator, t.bracket, t.content], color: "var(--color-ink)" },
  { tag: t.invalid, color: "var(--color-danger)" },
]);

export default function CodeEditor({
  value,
  language,
  onChange,
  onSave,
  label,
  readOnly,
}: {
  value: string;
  language: string;
  onChange: (v: string) => void;
  onSave: () => void;
  label: string;
  readOnly?: boolean;
}) {
  const extensions = useMemo(
    () => [
      ...languageExtension(language),
      jarvisTheme,
      syntaxHighlighting(jarvisHighlight),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ "aria-label": label }),
      EditorView.domEventHandlers({
        keydown: (e) => {
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
            e.preventDefault();
            onSave();
            return true;
          }
          return false;
        },
      }),
    ],
    [language, label, onSave],
  );
  return (
    <CodeMirror
      value={value}
      height="100%"
      className="h-full"
      theme="none"
      readOnly={readOnly}
      extensions={extensions}
      onChange={onChange}
      basicSetup={{ foldGutter: false, highlightActiveLine: true, autocompletion: true }}
    />
  );
}
