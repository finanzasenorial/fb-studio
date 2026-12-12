// Conector MCP de FB Studio para Muse (Cloudflare Worker, gratis).
//
// Privacidad: este conector NO tiene acceso a GitHub ni a las notas privadas.
// El propio sistema (GitHub y Oracle) le ENVÍA solo los avisos (fallas, publicaciones, reporte)
// y el resumen de hoy; Muse los lee de aquí.
//
// Direcciones (las claves son textos secretos guardados como "secrets" del Worker):
//   POST https://<worker>/entrada/<ESCRITURA>   ← el sistema manda avisos   {tipo, titulo, texto}  o  {tipo:"hoy", datos}
//   POST https://<worker>/mcp/<CLAVE>           ← Muse (protocolo MCP)
// Almacén: KV "AVISOS" (claves "avisos" = últimos 300 avisos, "hoy" = resumen del día).

const TOOLS = [
  {
    name: "fallas_recientes",
    description:
      "Fallas de FB Studio (publicación fallida, descarga bloqueada, cuentas de YouTube sin sesión, computadora de Oracle caída, etc.). " +
      "Pasa 'desde' con la fecha y hora ISO de la última falla que ya avisaste para recibir solo las nuevas. " +
      "Revísalo cada minuto y, si hay una nueva, avisa al usuario de inmediato por WhatsApp con el texto de la falla.",
    inputSchema: { type: "object", properties: { desde: { type: "string", description: "fecha y hora ISO; solo fallas posteriores" } } },
  },
  {
    name: "ultimos_avisos",
    description: "Últimos avisos de FB Studio de cualquier tipo (publicaciones de cada video, fallas, reporte diario), del más nuevo al más viejo.",
    inputSchema: { type: "object", properties: { cantidad: { type: "number", description: "cuántos (máx. 50, por defecto 15)" } } },
  },
  {
    name: "estado_de_hoy",
    description: "Progreso de hoy de cada página de Facebook: reels, historias e imágenes publicadas, meta, fallas y próxima publicación.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "reporte_del_dia",
    description: "Reporte diario (se genera a las 22:00): videos publicados, seguidores, vistas y fallas. Por defecto el más reciente.",
    inputSchema: { type: "object", properties: { fecha: { type: "string", description: "AAAA-MM-DD (opcional)" } } },
  },
];

const hoyMx = () => new Intl.DateTimeFormat("en-CA", { timeZone: "America/Mexico_City" }).format(new Date());
const leer = async (env, k, d) => (await env.AVISOS.get(k, "json")) ?? d;

async function llamar(env, name, args) {
  const avisos = await leer(env, "avisos", []);
  if (name === "fallas_recientes") {
    let f = avisos.filter((a) => a.tipo === "falla");
    if (args.desde) f = f.filter((a) => a.fecha > args.desde);
    return { fallas: f.slice(0, 30), hay_nuevas: f.length > 0 };
  }
  if (name === "ultimos_avisos") {
    return { avisos: avisos.slice(0, Math.min(50, args.cantidad || 15)) };
  }
  if (name === "estado_de_hoy") {
    const h = await leer(env, "hoy", null);
    if (!h || h.fecha !== hoyMx()) return { error: "Todavía no hay datos de hoy." };
    return h;
  }
  if (name === "reporte_del_dia") {
    const r = avisos.filter((a) => a.tipo === "reporte" && (!args.fecha || a.fecha.startsWith(args.fecha)));
    return r.length ? { reporte: r } : { error: "No hay reporte de esa fecha." };
  }
  throw new Error("Herramienta desconocida: " + name);
}

const rpc = (id, result) => ({ jsonrpc: "2.0", id, result });
const rpcErr = (id, code, message) => ({ jsonrpc: "2.0", id, error: { code, message } });

async function manejar(env, msg) {
  const { id, method, params } = msg;
  if (method === "initialize") {
    return rpc(id, {
      protocolVersion: (params && params.protocolVersion) || "2025-06-18",
      capabilities: { tools: {} },
      serverInfo: { name: "fb-studio", version: "2.0.0" },
      instructions:
        "FB Studio publica cada día videos en las páginas de Facebook del usuario. Revisa fallas_recientes cada minuto " +
        "y avisa al usuario por WhatsApp solo cuando haya una falla nueva. Usa estado_de_hoy y reporte_del_dia si pregunta.",
    });
  }
  if (method === "tools/list") return rpc(id, { tools: TOOLS });
  if (method === "tools/call") {
    try {
      const out = await llamar(env, params.name, params.arguments || {});
      return rpc(id, { content: [{ type: "text", text: JSON.stringify(out, null, 2) }] });
    } catch (e) {
      return rpc(id, { content: [{ type: "text", text: String(e.message || e) }], isError: true });
    }
  }
  if (method === "ping") return rpc(id, {});
  if (id === undefined) return null; // notificación
  return rpcErr(id, -32601, "Método no soportado: " + method);
}

async function entrada(req, env) {
  const m = await req.json();
  if (m.tipo === "hoy") {
    await env.AVISOS.put("hoy", JSON.stringify(m.datos || {}));
    return new Response("ok");
  }
  const avisos = await leer(env, "avisos", []);
  avisos.unshift({
    fecha: m.fecha || new Date().toISOString(),
    tipo: ["falla", "reporte", "publicacion"].includes(m.tipo) ? m.tipo : "aviso",
    origen: String(m.origen || "").slice(0, 40),
    titulo: String(m.titulo || "").slice(0, 200),
    texto: String(m.texto || "").slice(0, 3000),
  });
  await env.AVISOS.put("avisos", JSON.stringify(avisos.slice(0, 300)));
  return new Response("ok");
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "POST" && env.ESCRITURA && url.pathname === `/entrada/${env.ESCRITURA}`) return entrada(req, env);
    // La clave puede venir en la ruta (/mcp/<CLAVE>) o como token (Authorization: Bearer <CLAVE>, x-api-key, ?token=),
    // porque el formulario de conectores de Muse pide el sitio y el token por separado.
    const auth = (req.headers.get("authorization") || "").replace(/^(Bearer|Token|Basic)\s+/i, "").trim();
    const dada = [auth, req.headers.get("x-api-key") || "", url.searchParams.get("token") || ""];
    const ok = env.CLAVE && (url.pathname === `/mcp/${env.CLAVE}` || dada.includes(env.CLAVE));
    if (!ok) {
      // registro mínimo para diagnosticar conexiones (sin guardar valores de claves)
      const reg = (await env.AVISOS.get("intentos", "json")) || [];
      reg.unshift({ fecha: new Date().toISOString(), metodo: req.method, ruta: url.pathname.replace(/[a-f0-9]{24,}/g, "<x>"),
                    cabeceras: [...req.headers.keys()].filter((k) => !k.startsWith("cf-")), auth: auth ? auth.length : 0,
                    agente: (req.headers.get("user-agent") || "").slice(0, 80), query: [...url.searchParams.keys()] });
      await env.AVISOS.put("intentos", JSON.stringify(reg.slice(0, 30)));
      return new Response(JSON.stringify({ error: "No autorizado" }), { status: 401, headers: {
        "content-type": "application/json", "www-authenticate": 'Bearer realm="fb-studio"' } });
    }
    if (req.method === "GET") return new Response("Método no permitido", { status: 405 });
    if (req.method !== "POST") return new Response(null, { status: 204 });
    const body = await req.json();
    const lote = Array.isArray(body) ? body : [body];
    const res = (await Promise.all(lote.map((m) => manejar(env, m)))).filter(Boolean);
    if (!res.length) return new Response(null, { status: 202 });
    return new Response(JSON.stringify(Array.isArray(body) ? res : res[0]), {
      headers: { "content-type": "application/json" },
    });
  },
};
