import { defineConfig } from "wxt";

/**
 * Deterministic SPKI public key pinning dev unpacked extension ID:
 * chrome-extension://lihlbakgodeimfinabijgafiidaiafgl
 * Contains NO private key; omitted only when packaging a Chrome Web Store build
 * (GETSWYDD_CHROME_WEBSTORE_BUILD=true) where CWS assigns the production ID.
 */
const DEV_MANIFEST_PUBLIC_KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArShX6Xo8EmqGJ7lC+6QdiHlh1CV0wnwNbcOHE9MD/F4INfHiXXi6txoZZ2K1lOriOMBk/dv3K/EA+EG4u/v6vFfCiH6nIhcmiP08pBqWrivlh9eGBtJ8iM4SM5k9gkPGiMnADhEzCHO4EbtoLfi6wMmSoRNoJgbsQ1HmDeGsEQmJT9gtX/m1eDV5K52D6npQvxWMH3vddxJ3qDR/h4pN3+iFwcjnpf/UL4EvGplA72SbkdS/bghdNVshPVAukaVMRB4Gt/J3oOmZuMMs949OMOthC0ybH7L4w+SX5ajYXbdvrFOuLdG3oY4W3tOQsH3tdiXT1I63/WpIx56hycz4ZQIDAQAB";

export default defineConfig({
  srcDir: "src",
  modules: ["@wxt-dev/module-react"],
  manifest: () => {
    const includeDevKey = process.env.GETSWYDD_CHROME_WEBSTORE_BUILD !== "true";
    return {
      name: "Save to GetSwydd",
      short_name: "GetSwydd",
      description:
        "Save job & internship openings from the tab you are viewing privately to GetSwydd.",
      version: "0.1.0",
      permissions: ["activeTab", "scripting", "storage"],
      ...(includeDevKey ? { key: DEV_MANIFEST_PUBLIC_KEY } : {}),
      content_security_policy: {
        extension_pages: "script-src 'self'; object-src 'self';",
      },
      icons: {
        "16": "icon/16.png",
        "32": "icon/32.png",
        "48": "icon/48.png",
        "128": "icon/128.png",
      },
    };
  },
});
