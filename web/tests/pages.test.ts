import { expect, test } from "vitest";
import { pages, resolvePage } from "../src/pages";

test("all areas have distinct, reloadable links", () => {
	expect(pages).toHaveLength(9);
	for (const page of pages) expect(resolvePage(page.href)).toBe(page);
	expect(resolvePage("#/missing").name).toBe("Dashboard");
});
