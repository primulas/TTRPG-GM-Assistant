const api = {
    async get(endpoint) { return this.request(endpoint, { method: "GET" }); },
    async post(endpoint, data) { return this.request(endpoint, { method: "POST", body: JSON.stringify(data) }); },
    async put(endpoint, data) { return this.request(endpoint, { method: "PUT", body: JSON.stringify(data) }); },
    async delete(endpoint) { return this.request(endpoint, { method: "DELETE" }); },
    async request(endpoint, options) {
        if (!options.headers && options.method !== "GET" && !(options.body instanceof FormData)) {
            options.headers = { "Content-Type": "application/json" };
        }
        try {
            const res = await fetch(endpoint, options);
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || `Request failed: ${res.status}`);
            }
            return await res.json();
        } catch (error) {
            console.error(`API Error on ${endpoint}:`, error);
            throw error;
        }
    }
};
window.api = api;
