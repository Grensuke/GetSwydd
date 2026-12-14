import "@testing-library/jest-dom/vitest";
import { fakeBrowser } from "wxt/testing/fake-browser";

Object.assign(globalThis, {
  chrome: fakeBrowser,
});
