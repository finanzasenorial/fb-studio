// Conector MCP de FB Studio para Muse (Cloudflare Worker, gratis).
// Muse lo consulta para dar el reporte diario y avisar de fallas.
// Lee el estado que la nube guarda en el repositorio de GitHub (estado/*.json).
//
// Variables del Worker:
//   REPO   = "usuario/fb-studio"
//   CLAVE  = texto secreto; la dirección del conector es https://<worker>/mcp/<CLAVE>

const TOOLS = [
  {
    name: "estado_de_hoy",
    description: "Progreso de hoy de cada página de Facebook de FB Studio: videos descargados, imágenes, reels, historias y posts publicados, próxima publicación y actividad reciente.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "reporte_del_dia",
    description: "Reporte de un día (por defecto hoy): cuántos videos, historias y publicaciones se subieron a cada página y qué falló. Úsalo para el reporte de las 22:00.",
    inputSchema: { type: "object", properties: { fecha: { type: "string", description: "AAAA-MM-DD (opcional)" } } },
  },
  {
    name: "fallas_recientes",
    description: "Fallas de FB Studio (descargas bloqueadas, publicaciones fallidas, cookies vencidas). Devuelve solo las posteriores a 'desde' si se indica. Revísalo seguido y avisa al usuario de inmediato si hay alguna nueva.",
    inputSchema: { type: "object", properties: { desde: { type: "string", description: "fecha y hora ISO; solo fallas después de este momento" } } },
  },
];

async function leer(env, ruta) {
  const url = `https://raw.githubusercontent.com/${env.REPO}/main/${ruta}?t=${Date.now()}`;
  const r = await fetch(url, { cf: { cacheTtl: 0 } });
  if (!r.ok) return null;
  return r.json();
}

function hoyMx() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Mexico_City" }).format(new Date());
}

function resumenPagina(id, p) {
  return {
    pagina: id,
    meta_diaria: p.meta,
    videos_descargados: p.videos,
    imagenes_generadas: p.imagenes,
    posts_publicados: p.posts,
    reels_publicados: p.reels,
    historias_publicadas: p.historias,
    fallas: p.fallas || 0,
    estado: p.estado,
    proxima_publicacion: p.proximo,
    actividad_reciente: (p.actividad || []).slice(0, 8),
  };
}

async function llamar(env, name, args) {
  if (name === "estado_de_hoy") {
    const d = await leer(env, "estado/hoy.json");
    if (!d) return { error: "Todavía no hay estado de hoy." };
    return { fecha: d.fecha, paginas: Object.entries(d.paginas || {}).map(([id, p]) => resumenPagina(id, p)) };
  }
  if (name === "reporte_del_dia") {
    const fecha = (args && args.fecha) || hoyMx();
    let d = await leer(env, `estado/historial/${fecha}.json`);
    if (!d && fecha === hoyMx()) d = await leer(env, "estado/hoy.json");
    if (!d) return { error: `No hay datos del ${fecha}.` };
    const alertas = ((await leer(env, "estado/alertas.json")) || []).filter((a) => a.fecha.startsWith(fecha));
    return { fecha, paginas: Object.entries(d.paginas || {}).map(([id, p]) => resumenPagina(id, p)), fallas: alertas };
  }
  if (name === "fallas_recientes") {
    let a = (await leer(env, "estado/alertas.json")) || [];
    if (args && args.desde) a = a.filter((x) => x.fecha > args.desde);
    return { fallas: a.slice(0, 30) };
  }
  throw new Error("Herramienta desconocida: " + name);
}

function rpc(id, result) { return { jsonrpc: "2.0", id, result }; }
function rpcErr(id, code, message) { return { jsonrpc: "2.0", id, error: { code, message } }; }

async function manejar(env, msg) {
  const { id, method, params } = msg;
  if (method === "initialize") {
    return rpc(id, {
      protocolVersion: (params && params.protocolVersion) || "2025-06-18",
      capabilities: { tools: {} },
      serverInfo: { name: "fb-studio", version: "1.0.0" },
      instructions: "FB Studio publica cada día videos, historias e imágenes en las páginas de Facebook del usuario. Usa reporte_del_dia a las 22:00 y fallas_recientes para avisar de fallas al instante.",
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

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname !== `/mcp/${env.CLAVE}`) return new Response("No encontrado", { status: 404 });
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
