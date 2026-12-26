import { afterEach, describe, expect, it, vi } from "vitest";
import { setAccessToken } from "@/lib/api";
import { actorLabel, buildTree, ConflictError, isDocument, isPreviewable, pathProblem, slugify, workspace, type WsFile } from "@/lib/workspace";

const file = (path: string): WsFile => ({ path, size: 1, language: "text", version: 1, text: true, modified_at: "" });

describe("buildTree", () => {
  it("nests folders, folders first, alphabetical", () => {
    const tree = buildTree([file("b.py"), file("src/z.py"), file("a.md"), file("src/lib/x.py"), file("docs/guide.md")]);
    expect(tree.map((n) => n.name)).toEqual(["docs", "src", "a.md", "b.py"]);
    const src = tree.find((n) => n.name === "src")!;
    expect(src.children.map((n) => `${n.name}:${n.folder}`)).toEqual(["lib:true", "z.py:false"]);
    expect(src.children[0].children[0].path).toBe("src/lib/x.py");
  });
});

describe("pathProblem", () => {
  it.each(["notes.md", "src/app.py", "docs/My plan (v2).md"])("accepts %s", (p) => expect(pathProblem(p)).toBeNull());
  it.each(["", "/etc/passwd", "C:/x.txt", "../x", "a/../../b", ".env", "src/.git/config", "a|b", "trailing."])(
    "explains %s",
    (p) => expect(pathProblem(p)).toBeTypeOf("string"),
  );
});

describe("labels and kinds", () => {
  it("names who changed something", () => {
    expect(actorLabel("owner")).toBe("You");
    expect(actorLabel("external")).toBe("Outside JARVIS");
    expect(actorLabel("command")).toBe("A command");
    expect(actorLabel("coding", { coding: "Coding Agent" })).toBe("Coding Agent");
    expect(actorLabel("qa")).toBe("Qa Agent");
  });
  it("knows documents and previewable pages", () => {
    expect(isDocument("README.md")).toBe(true);
    expect(isDocument("app.py")).toBe(false);
    expect(isPreviewable("site/index.HTML")).toBe(true);
    expect(isPreviewable("style.css")).toBe(false);
  });
  it("makes safe file names from goals", () => {
    expect(slugify("Write a README for this project!")).toBe("write-a-readme-for-this-project");
    expect(slugify("???")).toBe("note");
  });
});

describe("workspace.save", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAccessToken(null);
  });

  it("sends the version the editor started from", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ path: "a.md", version: 3, operation: "edited" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setAccessToken("t");
    await expect(workspace.save("p1", "a.md", "hi", 2)).resolves.toEqual({ path: "a.md", version: 3, operation: "edited" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/workspace/projects/p1/file");
    expect(JSON.parse(String(init.body))).toEqual({ path: "a.md", content: "hi", base_version: 2, create: false });
  });

  it("turns a 409 edit conflict into a ConflictError carrying the merge", async () => {
    const body = { code: "edit-conflict", detail: "changed", path: "a.md", current_version: 4, current: "x\n", merged: "y\nx\n", conflicts: 0, changed_by: "coding", status: 409, title: "Conflict", type: "edit-conflict" };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 409 })));
    const err = await workspace.save("p1", "a.md", "y\n", 2).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ConflictError);
    expect((err as ConflictError).conflict.merged).toBe("y\nx\n");
    expect((err as ConflictError).conflict.changed_by).toBe("coding");
  });
});
