import { productionOrigin, proxyRequest } from "../server/proxy.mjs";

export default {
  async fetch(request) {
    return proxyRequest(request, { origin: productionOrigin() });
  },
};
