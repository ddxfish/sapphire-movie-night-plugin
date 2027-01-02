// Movie Night — the board. A free-mount game on the Game Room rail ({mount,
// unmount}: we own the stage). The shelf is the films in the sources the
// person added (+ Folder: a picker that walks the folders of the Sapphire
// machine); a film streams from a plugin route into a <video>, with its
// subtitles (a file beside it, or a track inside it) as a <track>.
//
// Her part is the SERVER's (watch.py). The board only says where the film is:
// a beat every few seconds while a film is on the stage. From those the
// server holds her clock (the room's own timer: the sidebar's Cadence, and
// its pill says when her next line comes) while nothing plays, shows her a
// sheet of frames and the dialogue since her last line when it runs out, and
// gives every message the person types the film's name and place. A beat
// that says "paused" is "nothing is going by": her line waits for it.
//
// The film ducks under her voice (the gear: duck). Hold T or the mic button
// and speak: your words go to her with the server's frames of the last stretch.
import * as audio from '/static/audio.js';
import { on as busOn } from '/static/core/event-bus.js';
import { getSttEnabled, getSttReady, getIsProc } from '/static/core/state.js';
import { hasPendingUploadImages, getPendingUploadImages, removePendingUploadImage } from '/static/ui-images.js';
import { updateImagePreviewArea } from '/static/handlers/send-handlers.js';
import { showToast } from '/static/shared/toast.js';
const GAME = 'movie-night';
const API = '/api/plugin/game-movie-night/';
const LS_TAB = 'movie:tab', LS_SORT = 'movie:sort', LS_CANT = 'movie:cant:';
const BEAT_MS = 5000;           // how often the server hears where the film is
const SHELF_MS = 30000;         // ...and that the shelf is open: her clock stays held there (the room's pill says "waiting")
const CHECKPOINT_S = 15;        // how often "where you are" is saved while playing
const BOARD = Math.random().toString(36).slice(2, 12);      // this page's board: the server listens to one board per film
let beatN = Date.now();         // this board's beats, counted: the server drops one it handles after a later one
const LS_WINDOW = 'movie:window';
const FIRST_SAVE_S = 60;        // a film other than the one you were in is saved as "where you are" after this much of it
const TOOLS_SHARE = 0.3;        // her tools taking this much of the model's window is worth a word
const TALK_KEY = 't';
const AUDIO_OK = new Set(['aac', 'mp3', 'opus', 'vorbis', 'flac', 'pcm_s16le', 'pcm_s24le']);
const NAMES = { hevc: 'H.265', h264: 'H.264', ac3: 'AC3', eac3: 'E-AC3', dts: 'DTS', truehd: 'TrueHD', mpeg4: 'MPEG-4', mpeg2video: 'MPEG-2' };

const CSS = `
.mn { display:flex; flex-direction:column; flex:1 1 auto; min-height:0; height:100%; }
.mn-shelf { max-width:780px; width:100%; margin:0 auto; padding:22px 20px; display:flex; flex-direction:column; flex:1 1 auto; min-height:0; box-sizing:border-box; }
.mn-shelf h2 { margin:0 0 10px; }
.mn-continue { padding:10px 14px; border:1px solid var(--accent,#5ab0ff); border-radius:8px; cursor:pointer; margin-bottom:12px; }
.mn-bar { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:10px; }
.mn-tabs { display:flex; gap:4px; flex-wrap:wrap; }
.mn-tab { border:1px solid var(--border,#2a3040); background:transparent; color:inherit; border-radius:14px; padding:4px 12px; cursor:pointer; }
.mn-tab.on { border-color:var(--accent,#5ab0ff); box-shadow:0 0 0 1px var(--accent,#5ab0ff); }
.mn-bar input { flex:1 1 160px; min-width:120px; padding:6px 10px; border-radius:8px; border:1px solid var(--border,#2a3040); background:transparent; color:inherit; }
.mn-bar select { flex:none; width:auto; padding:6px 26px 6px 8px; border-radius:8px; border:1px solid var(--border,#2a3040); background:transparent; color:inherit; }
.mn-list { flex:1 1 auto; min-height:0; overflow-y:auto; display:flex; flex-direction:column; gap:4px; }
.mn-row { display:grid; grid-template-columns:1fr auto; grid-template-areas:"title meta" "sub meta"; gap:0 10px; padding:8px 12px; border:1px solid var(--border,#2a3040); border-radius:8px; cursor:pointer; }
.mn-row:hover { border-color:var(--accent,#5ab0ff); }
.mn-showhead { display:flex; gap:10px; align-items:center; flex-wrap:wrap; padding:2px 0 6px; }
.mn-season { margin-top:8px; padding:2px 4px; font-size:0.85em; letter-spacing:0.06em; text-transform:uppercase; color:var(--text-secondary,#8a8fa3); }
.mn-title { grid-area:title; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.mn-sub { grid-area:sub; color:var(--text-secondary,#8a8fa3); font-size:0.85em; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-height:1em; }
.mn-meta { grid-area:meta; align-self:center; color:var(--text-secondary,#8a8fa3); font-size:0.85em; white-space:nowrap; display:flex; gap:8px; align-items:center; }
.mn-badge { border:1px solid var(--warning,#f0a050); color:var(--warning,#f0a050); border-radius:10px; padding:0 7px; font-size:0.85em; }
.mn-note { color:var(--text-secondary,#8a8fa3); font-size:0.9em; margin:10px 0 0; }
.mn-view { color:var(--text-secondary,#8a8fa3); font-size:0.9em; margin:10px 0 0; }
.mn-view summary { cursor:pointer; width:max-content; opacity:0.8; }
.mn-view p { margin:6px 0 0 16px; max-width:70ch; }
.mn-view p.tip { color:var(--warning,#f0a050); }
.mn-srcs { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-bottom:10px; }
.mn-src { display:inline-flex; flex:0 1 auto; min-width:0; max-width:100%; white-space:nowrap; gap:6px; align-items:center; border:1px solid var(--border,#2a3040); border-radius:8px; padding:3px 6px 3px 10px; font-size:0.85em; }
.mn-src.bad { border-color:var(--warning,#f0a050); color:var(--warning,#f0a050); }
.mn-src button { border:0; background:transparent; color:inherit; cursor:pointer; opacity:0.6; padding:0 4px; }
.mn-cat { flex:none; width:auto; border:1px solid var(--border,#2a3040); background-color:var(--bg-secondary,#161b26); color:inherit; border-radius:6px; padding:1px 22px 1px 6px; font:inherit; font-size:0.92em; cursor:pointer; }
.mn-src button:hover { opacity:1; }
.mn-add { border:1px dashed var(--accent,#5ab0ff); background:transparent; color:inherit; border-radius:8px; padding:4px 12px; cursor:pointer; }
.mn-pick { flex:1 1 auto; min-height:0; display:flex; flex-direction:column; border:1px solid var(--accent,#5ab0ff); border-radius:10px; padding:12px; }
.mn-pick-path { font-family:monospace; font-size:0.9em; margin-bottom:8px; overflow-wrap:anywhere; }
.mn-pick-list { flex:1 1 auto; min-height:120px; overflow-y:auto; display:flex; flex-direction:column; gap:2px; }
.mn-dir { padding:6px 10px; border-radius:6px; cursor:pointer; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.mn-dir:hover { background:rgba(90,176,255,0.12); }
.mn-pick-list > *, .mn-list > * { flex:none; }
.mn-dir.going { opacity:0.55; }
.mn-scan { margin-bottom:10px; font-size:0.9em; color:var(--text-secondary,#8a8fa3); }
.mn-scan:empty { display:none; }
.mn-scan-row + .mn-scan-row { margin-top:8px; }
.mn-scan-bar { height:6px; border-radius:3px; background:var(--border,#2a3040); overflow:hidden; margin-top:5px; }
.mn-scan-bar i { display:block; height:100%; border-radius:3px; background:var(--accent,#5ab0ff); }
.mn-scan-bar.going i { width:30%; animation:mn-scan 1.3s ease-in-out infinite alternate; }
@keyframes mn-scan { from { margin-left:0; } to { margin-left:70%; } }
.mn-pick-bar { display:flex; gap:8px; align-items:center; margin-top:10px; flex-wrap:wrap; }
.mn-pick-bar button { border:1px solid var(--border,#2a3040); background:transparent; color:inherit; border-radius:8px; padding:6px 14px; cursor:pointer; }
.mn-pick-bar button.go { border-color:var(--accent,#5ab0ff); }
.mn-pick-bar button:disabled { opacity:0.4; cursor:default; }
.mn-msg { min-height:1.4em; margin-top:8px; font-size:0.9em; color:var(--text-secondary,#8a8fa3); }
.mn-msg.bad { color:var(--warning,#f0a050); }
.mn-stage { position:relative; flex:1 1 auto; min-height:240px; background:#000; border-radius:10px; overflow:hidden; outline:none; }
.mn-stage video { position:absolute; inset:0; width:100%; height:100%; display:block; background:#000; }
.mn-tools { position:absolute; top:8px; right:8px; max-width:calc(100% - 16px); display:flex; flex-wrap:wrap; justify-content:flex-end; gap:6px; opacity:0.25; transition:opacity 0.2s; z-index:2; }
.mn-stage:hover .mn-tools, .mn-stage:focus-within .mn-tools, .mn-tools.warn { opacity:0.9; }
.mn-tools button { border:1px solid rgba(255,255,255,0.3); background:rgba(0,0,0,0.6); color:#fff; border-radius:6px; padding:4px 9px; cursor:pointer; user-select:none; }
.mn-tools button.on { background:rgba(200,40,40,0.85); }
.mn-cc { position:absolute; top:44px; right:8px; z-index:5; display:none; max-width:min(340px, calc(100% - 16px)); background:rgba(0,0,0,0.88); color:#fff; border:1px solid rgba(255,255,255,0.3); border-radius:8px; padding:10px 12px; font-size:0.9em; }
.mn-cc.on { display:block; }
.mn-cc p { margin:0 0 8px; }
.mn-cc button { border:1px solid rgba(255,255,255,0.4); background:transparent; color:#fff; border-radius:6px; padding:3px 9px; cursor:pointer; margin-right:6px; }
.mn-talking { position:absolute; left:12px; top:10px; padding:6px 14px; border-radius:16px; background:rgba(200,40,40,0.85); color:#fff; font-size:0.9em; z-index:2; display:none; }
.mn-talking.on { display:block; }
.mn-say { position:absolute; left:12px; bottom:64px; max-width:min(560px,70%); color:#fff; background:rgba(0,0,0,0.78); border-left:3px solid var(--accent,#5ab0ff); padding:8px 12px; border-radius:6px; display:none; z-index:3; line-height:1.4; font-size:0.9em; pointer-events:none; }
.mn-say.on { display:block; }
.mn-say.bad { border-left-color:var(--warning,#f0a050); }
.mn-err { position:absolute; left:50%; top:45%; transform:translate(-50%,-50%); max-width:70%; text-align:center; color:#fff; background:rgba(0,0,0,0.78); padding:14px 18px; border-radius:10px; display:none; z-index:3; line-height:1.4; }
.mn-err.on { display:block; }
.mn-fromstart { position:absolute; left:50%; top:62%; transform:translateX(-50%); display:none; z-index:3; border:1px solid rgba(255,255,255,0.4); background:rgba(0,0,0,0.7); color:#fff; border-radius:8px; padding:8px 16px; cursor:pointer; }
.mn-fromstart.on { display:block; }
.mn-ask { position:absolute; left:50%; top:45%; transform:translate(-50%,-50%); display:none; gap:10px; z-index:4; }
.mn-ask.on { display:flex; }
.mn-ask button { border:1px solid rgba(255,255,255,0.4); background:rgba(0,0,0,0.8); color:#fff; border-radius:8px; padding:10px 18px; cursor:pointer; }
.mn-onboard { position:absolute; inset:0; z-index:1; display:none; flex-direction:column; align-items:center; justify-content:center; gap:14px; background:#05070b; color:#fff; text-align:center; padding:20px; }
.mn-onboard.on { display:flex; }
.mn-ob-where { font-size:1.15em; }
.mn-ob-time { font-size:1.6em; font-variant-numeric:tabular-nums; }
.mn-ob-row { display:flex; gap:10px; }
.mn-ob-row button { border:1px solid rgba(255,255,255,0.4); background:rgba(255,255,255,0.06); color:#fff; border-radius:8px; padding:10px 18px; cursor:pointer; font-size:1em; min-width:72px; }
.mn-ob-row button:disabled { opacity:0.5; cursor:default; }
.mn-ob-tip { margin:0; max-width:420px; font-size:0.85em; opacity:0.7; line-height:1.4; }
.mn-undo { border:0; background:transparent; color:var(--accent,#5ab0ff); cursor:pointer; padding:0 4px; text-decoration:underline; }
.gr-stagecol:fullscreen { background:#000; padding:0; gap:0; }
.gr-stagecol:fullscreen .mn-stage { border-radius:0; }
/* her line sits at the top of a film: the bottom is the film's own subtitles and
   the scrub bar. Not a button here either (a click opened the chat rail, which a
   fullscreen film cannot show, and that silenced every later line). */
.gr-stagecol:has(.mn-stage) .gr-caption { top:14px; bottom:auto; pointer-events:none; }
/* The chat beside a playing film is the lines only, over the picture: no panel behind them, and what is not
   a line is not there for the mouse (Krem, 2026-12-30: the panel sat on the film's volume). It keeps clear
   of the buttons at the top and the film's own bar at the bottom. On the shelf it is the room's panel. */
.gr-mode-fullscreen:has(.mn-stage) .gr-rail-slot { background:transparent; border-color:transparent; box-shadow:none; pointer-events:none; top:46px; bottom:64px; }
.gr-mode-fullscreen:has(.mn-stage) #chatbg { background:transparent !important; }
.gr-mode-fullscreen:has(.mn-stage) #chatbg-overlay { background:transparent; scrollbar-width:none; }
.gr-mode-fullscreen:has(.mn-stage) #motion-layer { display:none; }
.gr-mode-fullscreen:has(.mn-stage) #chat-container { padding:6px 10px 6px 18px; }
.gr-mode-fullscreen:has(.mn-stage) .message-content,
.gr-mode-fullscreen:has(.mn-stage) .message .toolbar,
.gr-mode-fullscreen:has(.mn-stage) .msg-avatar { pointer-events:auto; }
.gr-mode-fullscreen:has(.mn-stage) .message-content { box-shadow:0 2px 10px rgba(0,0,0,0.5); }
`;

let G = null;          // the mounted board
let P = null;          // the playing film, when there is one

export const game = {
    id: GAME,
    ownCast: true,              // 📺 on the film puts it on a board with its sound: the room's own stage cast is not offered
    async mount(el, ctx) {
        shut();
        if (!document.getElementById('mn-css')) {
            const s = document.createElement('style'); s.id = 'mn-css'; s.textContent = CSS; document.head.appendChild(s);
        }
        G = { el, ctx, files: [], sources: [], tab: load(LS_TAB) || 'all', sort: load(LS_SORT) || 'name', q: '',
              settings: {}, watching: null, msg: '', bad: false, picker: null,
              toolsChecked: false, quiet: 0, unsubs: [busOn('voice_turn_end', herTurnEnds), busOn('movie_night_do', (d) => doThese(d?.do, d?.chat, d?.board))] };
        const me = G;
        G.shelfT = setInterval(() => { if (G === me && !P) sendBeat(null); }, SHELF_MS);
        G.busy = 'Reading your library…';            // (a folder on a slow disk holds the library's answer: said, not a blank board;
        shelf(); scanWatch();                        //  no film is on this first shelf, so none can be clicked before the boards are asked)
        let st = ctx.state();
        try {
            // a fresh session: the room has no state for it yet, the reply IS the state
            // (beside a plain chat the host brings the state: a new session writes a "sit down" pair into the chat)
            if ((!st || !st.round) && !ctx.beside) st = await ctx.api(`play/${GAME}/new-session`, 'POST', { session: ctx.session() });
        } catch (e) { /* the shelf still works; the room shows its own error */ }
        if (G !== me) return;
        G.watching = st?.watching || null;
        const gs = await ctx.api(`play/${GAME}/settings`).catch(() => ({}));
        if (G !== me) return;
        G.settings = gs?.settings || {};
        await refresh();
        let c = await castState();
        if (!c && G === me) c = await castState();                  // once more: a film on a board must not be played here as well
        if (G !== me) return;
        G.busy = '';                                                // (the films are painted only now: one on a board is not offered here first)
        G.boards = c?.boards || [];
        G.cast = c?.cast || null;
        // a film of this session is on a board (the room was closed and opened again): this page is its remote
        if (G.cast && G.files.some(x => x.id === G.cast.id)) { play(G.cast.id); return; }
        if (G === me) { shelf(); sendBeat(null); }                  // the shelf: the server knows no film is on
    },
    unmount() { shut(); document.getElementById('mn-css')?.remove(); },
};

// The board is going: the film, then what the board itself holds.
function shut() {
    teardown();
    if (!G) return;
    for (const off of G.unsubs || []) { try { off(); } catch (_) { /* already off */ } }
    clearTimeout(G.again);
    clearInterval(G.shelfT);
    clearInterval(G.scanT);
    G = null;
}

// ── small things ─────────────────────────────────────────────────────────────

function load(k) { try { return localStorage.getItem(k) || ''; } catch (_) { return ''; } }
function store(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* private window */ } }
const gb = (n) => n >= 1073741824 ? (n / 1073741824).toFixed(1) + ' GB' : (n / 1048576).toFixed(0) + ' MB';
const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
function clock(sec) {
    sec = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(s).padStart(2, '0');
}

async function call(path) {
    const res = await fetch(API + path, { credentials: 'same-origin', cache: 'no-store' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || data.detail || ('HTTP ' + res.status));
    return data;
}

function post(url, body, keepalive = false, method = 'POST', signal = undefined) {
    return fetch(url, {
        method, keepalive, signal, credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
        body: JSON.stringify(body),
    });
}

// A change on one of this plugin's own doors: the reply, or its error in words.
async function send(method, path, body = {}) {
    const res = await post(API + path, body, false, method);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || data.detail || ('HTTP ' + res.status));
    return data;
}

// The shelf's line under the list. While a film plays it is kept for the shelf.
function say(text, bad = false) {
    if (!G) return;
    G.msg = text || ''; G.bad = !!bad;
    const el = G.el.querySelector('.mn-msg');
    if (el) { el.textContent = G.msg; el.classList.toggle('bad', G.bad); }
}

// A word to the person over the film: inside the stage, so fullscreen shows
// it (the app's toasts live outside the fullscreen element and are never seen).
// One at a time: a word that comes while another is up waits its turn. (Four
// can come in a film's first second: her voice is off, no subtitles, an HDR
// picture, the H.265 hint. Each used to wipe the one before it.) The one on
// screen is cut to a few seconds when others wait.
function tell(text, bad = false, ms = 9000) {
    const run = P;
    if (!run) { say(text, bad); return; }
    const el = run.stage.querySelector('#mn-say');
    if (!el) return;
    const show = (w) => {
        const ms = (run.says || []).length ? Math.min(w.ms, 5000) : w.ms;     // others wait behind it
        el.textContent = w.text; el.classList.toggle('bad', !!w.bad); el.classList.add('on');
        run.saying = { text: w.text, until: Date.now() + ms };
        clearTimeout(run.sayT);
        run.sayT = setTimeout(next, ms);
    };
    const next = () => {
        run.saying = null;
        const w = (run.says || []).shift();
        if (w && P === run) show(w); else el.classList.remove('on');
    };
    if (!run.saying) { show({ text, bad, ms }); return; }
    run.says = run.says || [];
    if (run.saying.text === text || run.says.some(w => w.text === text)) return;
    if (run.says.length >= 5) run.says.shift();
    run.says.push({ text, bad, ms });
    if (run.saying.until - Date.now() > 4000) { run.saying.until = Date.now() + 4000; clearTimeout(run.sayT); run.sayT = setTimeout(next, 4000); }
}

// ── the shelf ────────────────────────────────────────────────────────────────

async function refresh() {
    try {
        const lib = await call('library');
        if (!G) return;
        G.files = lib.files || []; G.sources = lib.sources || []; G.cats = lib.categories || [];
        if (G.tab !== 'all' && !G.sources.some(s => s.category === G.tab)) G.tab = 'all';   // (a tab kept from before: a source's id)
        // a NAS whose first walk is still going: asked again until its films are in
        clearTimeout(G.again);
        if (G.sources.some(s => s.state === 'reading')) {
            const me = G;
            G.again = setTimeout(async () => { if (G !== me) return; await refresh(); if (G === me && !P && !G.picker) shelf(); }, 3000);
        }
        scanWatch();
    } catch (e) { if (G) { G.files = []; say(e.message, true); } }
}

// ── a folder or a NAS being read: said while it happens ──────────────────────
// The first read of a NAS takes as long as its folders are many, and a folder on a slow disk holds the
// library's own answer. What the server has opened and found so far is asked every second and shown: a bar
// of how far it is through the top two levels of folders (a stripe that moves while that is not known).
const reading = () => G.sources.filter(s => s.state === 'reading');

function scanHtml() {
    const esc = G.ctx.esc, going = G.prog || {};
    const ids = G.busy ? Object.keys(going) : reading().map(s => s.id);
    const row = (label, p) => {
        const found = p ? ` ${p.videos} video${p.videos === 1 ? '' : 's'} in ${p.folders} folder${p.folders === 1 ? '' : 's'} so far.` : '';
        const bar = p && p.part != null ? `<div class="mn-scan-bar"><i style="width:${Math.round(p.part * 100)}%"></i></div>` : '<div class="mn-scan-bar going"><i></i></div>';
        return `<div class="mn-scan-row">${label ? `Reading <b>${esc(label)}</b>…` : esc(G.busy)}${found}${bar}</div>`;
    };
    return ids.map(id => row(going[id]?.label || srcOf(id)?.label || 'a folder', going[id])).join('') || (G.busy ? row('', null) : '');
}

function scanPaint() {
    const el = G?.el.querySelector('#mn-scan');
    if (!el) return;
    const html = scanHtml();
    if (el.dataset.was !== html) { el.dataset.was = html; el.innerHTML = html; }     // (the same words again: the stripe is not started over)
}

function scanWatch() {
    if (!G || G.scanT) return;
    const me = G;
    const need = () => G === me && !P && (G.busy || reading().length);
    if (!need()) return;
    G.scanT = setInterval(async () => {
        if (!need()) { clearInterval(me.scanT); me.scanT = null; if (G === me) { G.prog = {}; scanPaint(); } return; }
        let d;
        try { d = await call('progress'); } catch (_) { return; }       // a blip: the stripe still moves
        if (G !== me) return;
        const was = G.prog || {};
        G.prog = d.reading || {};
        scanPaint();
        // a walk that was going has ended: its films are asked for now, not at the next slow look
        if (!G.busy && reading().some(s => was[s.id] && !G.prog[s.id])) {
            clearTimeout(G.again);
            await refresh();
            if (G === me && !P && !G.picker) shelf();
        }
    }, 1000);
}

// What a source holds is its category (Movies, TV, Sports...): the tabs are the categories in use, in
// the shelf's own order, and a folder's name is only its name. One of them is said with the right word.
const NOUN = { movies: 'film', tv: 'episode' };
const counted = (n, cat) => `${n} ${NOUN[cat] || 'video'}${n === 1 ? '' : 's'}`;
const catsInUse = () => (G.cats || []).filter(c => G.sources.some(s => s.category === c.id));

function filtered() {
    const q = G.q.trim().toLowerCase();
    const cat = Object.fromEntries(G.sources.map(s => [s.id, s.category]));
    let list = G.files.filter(f => (G.tab === 'all' || cat[f.source] === G.tab)
        && (!q || f.title.toLowerCase().includes(q) || f.name.toLowerCase().includes(q) || (f.folder || '').toLowerCase().includes(q)));
    if (G.sort === 'new') list = [...list].sort((a, b) => b.mtime - a.mtime);
    else if (G.sort === 'size') list = [...list].sort((a, b) => b.size - a.size);
    else {
        // A to Z: an episode stands under its show's name (one with no number in its name is called by its own
        // title, and put the whole show under B for "Blooper Reel")
        const az = (f) => isEp(f) ? showName(f) + ' ' + f.title : f.title;
        list = [...list].sort((a, b) => az(a).localeCompare(az(b)) || a.name.localeCompare(b.name));
    }
    return list;
}

const SRC_WORDS = { missing: 'folder not found', unreadable: "Sapphire can't read this folder", offline: 'not answering', reading: 'being read…' };

function sourcesHtml() {
    const esc = G.ctx.esc;
    return G.sources.map(s => {
        const bad = SRC_WORDS[s.state];
        const where = s.kind === 'device' ? `${s.device}: ${s.path || 'its top'}${s.why ? ' · ' + s.why : ''}` : s.path;
        const cats = `<select class="mn-cat" data-cat="${esc(s.id)}" title="What this folder holds: its tab on the shelf">${(G.cats || []).map(c => `<option value="${esc(c.id)}"${c.id === s.category ? ' selected' : ''}>${esc(c.label)}</option>`).join('')}</select>`;
        return `<span class="mn-src${bad && s.state !== 'reading' ? ' bad' : ''}" title="${esc(where)}">${s.kind === 'device' ? '🗄️ ' : ''}${esc(s.label)} · ${esc(bad || counted(s.files, s.category))}${cats}<button type="button" data-rm="${esc(s.id)}" title="Take this source off the shelf (its films are not touched)">✕</button></span>`;
    }).join('') + '<button type="button" class="mn-add" id="mn-add" title="Add a folder of films on the Sapphire machine">+ Folder</button>'
        + '<button type="button" class="mn-add" id="mn-nas" title="Add a folder of films on a NAS or another computer (a network share)">+ NAS</button>';
}

// ── TV: a show is ONE row on the shelf, and opens to its episodes by season ──
// An episode is a file of a TV source whose name or folders say where it sits in a show (the server's `ep`:
// show, season, episode, title). The same show in two TV folders is one show. A search lists episodes singly.
const srcOf = (id) => G.sources.find(s => s.id === id);
const isEp = (f) => !!f.ep && srcOf(f.source)?.category === 'tv';
const showName = (f) => f.ep.show || srcOf(f.source)?.label || 'Show';
const showKey = (f) => f.ep.show ? 'n:' + f.ep.show.toLowerCase().replace(/[^a-z0-9]+/g, '') : 's:' + f.source;
const epMark = (f) => f.ep.episode == null ? '' : `S${String(f.ep.season).padStart(2, '0')}E${String(f.ep.episode).padStart(2, '0')}`;
// in the order they are watched: seasons, then the numbered episodes, then what has no number by name; specials last
const epOrder = (a, b) => ((a.ep.season === 0) - (b.ep.season === 0)) || (a.ep.season - b.ep.season)
    || ((a.ep.episode == null) - (b.ep.episode == null)) || ((a.ep.episode || 0) - (b.ep.episode || 0)) || a.name.localeCompare(b.name);
const episodesOf = (key) => G.files.filter(f => isEp(f) && showKey(f) === key).sort(epOrder);

// The episode after this one in its show, or null: for the shelf's "Next" once one has been watched to its end.
function nextEpisode(id) {
    const f = G.files.find(x => x.id === id);
    if (!f || !isEp(f)) return null;
    // (a show's specials are not what comes after its last episode: they are offered only from one of themselves)
    const all = episodesOf(showKey(f)).filter(x => (x.ep.season === 0) === (f.ep.season === 0));
    return all[all.findIndex(x => x.id === id) + 1] || null;
}

function filmRow(f, title, sub) {
    const esc = G.ctx.esc;
    return `
        <div class="mn-row" data-id="${esc(f.id)}" title="${esc(f.name)}">
          <span class="mn-title">${esc(title ?? f.title)}</span>
          <span class="mn-sub">${esc(sub ?? (f.folder || ''))}</span>
          <span class="mn-meta"><span>${esc(gb(f.size))}</span></span>
        </div>`;
}

function showHtml(key) {
    const esc = G.ctx.esc, eps = episodesOf(key);
    if (!eps.length) { G.show = null; return null; }
    const at = G.watching?.id;
    let season = null, out = `<div class="mn-showhead"><button type="button" class="mn-add" id="mn-show-back">← back</button><b>📺 ${esc(showName(eps[0]))}</b><span class="mn-note" style="margin:0">${eps.length} episode${eps.length === 1 ? '' : 's'}</span></div>`;
    for (const f of eps) {
        if (f.ep.season !== season) {
            season = f.ep.season;
            out += `<div class="mn-season">${season === 0 ? 'Specials' : 'Season ' + season}</div>`;
        }
        const here = f.id === at ? (G.watching.done ? ' · watched' : ` · you are at ${clock(G.watching.t)}`) : '';
        out += filmRow(f, f.ep.episode == null ? f.ep.title : `${f.ep.episode}. ${f.ep.title || epMark(f)}`, epMark(f) + here);
    }
    return out;
}

// A library of thousands: the shelf paints this many rows and says how many more there are (the search finds
// the rest). A show's own page is never cut: its episodes are what was asked for.
const MAX_ROWS = 300;
const moreHtml = (n) => n > 0 ? `<div class="mn-note">…and ${n} more. Type in the search to find one.</div>` : '';

function rowsHtml(list) {
    const esc = G.ctx.esc;
    if (G.show && !G.q.trim()) { const one = showHtml(G.show); if (one !== null) return one; }
    if (G.q.trim()) return list.slice(0, MAX_ROWS).map(f => filmRow(f)).join('') + moreHtml(list.length - MAX_ROWS);
    const shows = new Map(), byShow = new Map();
    for (const f of G.files) if (isEp(f)) { const k = showKey(f); if (!byShow.has(k)) byShow.set(k, []); byShow.get(k).push(f); }
    let out = '', rows = 0, more = 0;
    for (const f of list) {
        const key = isEp(f) ? showKey(f) : null;
        if (key && shows.has(key)) continue;           // the show's row stands where its first episode fell in this order
        if (key) shows.set(key, true);
        if (rows >= MAX_ROWS) { more++; continue; }
        rows++;
        if (!key) { out += filmRow(f); continue; }
        const eps = byShow.get(key) || [], seasons = new Set(eps.map(e => e.ep.season).filter(n => n !== 0)).size;
        out += `
        <div class="mn-row mn-show" data-show="${esc(key)}">
          <span class="mn-title">📺 ${esc(showName(f))}</span>
          <span class="mn-sub">${seasons > 1 ? seasons + ' seasons · ' : ''}${eps.length} episode${eps.length === 1 ? '' : 's'}</span>
          <span class="mn-meta"><span>${esc(gb(eps.reduce((n, e) => n + e.size, 0)))}</span></span>
        </div>`;
    }
    return out + moreHtml(more);
}

function shelf() {
    if (!G || P) return;                             // a late answer (a source removed, the library) must not paint over a film
    const esc = G.ctx.esc;
    const mine = G.el.contains(document.activeElement);      // beside a chat the person may be typing THERE: a repaint must not take the keys
    G.ctx.stageInfo('');
    if (G.picker) { pickerPaint(); return; }
    const w = G.watching;
    const next = w?.id && w.done ? nextEpisode(w.id) : null;       // an episode watched to its end: the one after it
    const rows = rowsHtml(filtered());
    const tabs = [['all', 'All'], ...catsInUse().map(c => [c.id, c.label])];
    G.el.innerHTML = `
      <div class="mn"><div class="mn-shelf">
        <h2>🎬 Movie Night</h2>
        ${w?.id && !w.done ? `<div class="mn-continue" id="mn-continue">▶ Continue <b>${esc(w.title || 'the film')}</b> at ${esc(clock(w.t))}</div>` : ''}
        ${next ? `<div class="mn-continue" id="mn-next">▶ Next episode: <b>${esc(next.title)}</b></div>` : ''}
        <div class="mn-srcs">${sourcesHtml()}</div>
        <div class="mn-scan" id="mn-scan"></div>
        <div class="mn-bar">
          ${tabs.length > 2 ? `<div class="mn-tabs">${tabs.map(([k, label]) => `<button type="button" class="mn-tab${G.tab === k ? ' on' : ''}" data-tab="${esc(k)}">${esc(label)}</button>`).join('')}</div>` : ''}
          <input id="mn-q" type="search" placeholder="search" value="${esc(G.q)}" autocomplete="off">
          <select id="mn-sort">${[['name', 'A to Z'], ['new', 'newest'], ['size', 'largest']].map(([v, l]) => `<option value="${v}"${G.sort === v ? ' selected' : ''}>${l}</option>`).join('')}</select>
        </div>
        <div class="mn-list">${rows || `<div class="mn-note">${(G.busy || reading().length) && !G.files.length
            ? ''                                           // being read: the bar above says so, "no video files" is not known yet
            : !G.sources.length
            ? 'Nothing to watch yet. Press + Folder for a folder on the Sapphire machine, or + NAS for one on a network share: films, TV, sports, your own videos.'
            : (G.files.length ? 'Nothing here matches.' : 'No video files in those folders (five folders deep).')}</div>`}</div>
        <div class="mn-msg${G.bad ? ' bad' : ''}">${esc(G.msg)}</div>
        ${cantHtml()}
        <p class="mn-note">Click a film to watch it here with her. Hold T to talk to her while it plays, or just type in the chat.</p>
        <details class="mn-view" id="mn-view"${G.viewOpen ? ' open' : ''}><summary>How much of a film she keeps in view</summary>${viewHtml()}</details>
      </div></div>`;
    scanPaint();
    const view = G.el.querySelector('#mn-view');
    view.ontoggle = () => { G.viewOpen = view.open; if (view.open) readView(); };
    G.el.querySelectorAll('.mn-tab').forEach(b => b.onclick = () => { G.tab = b.dataset.tab; G.show = null; store(LS_TAB, G.tab); shelf(); });
    const q = G.el.querySelector('#mn-q');
    q.oninput = () => { G.q = q.value; paintList(); };
    G.el.querySelector('#mn-sort').onchange = (e) => { G.sort = e.target.value; store(LS_SORT, G.sort); shelf(); };
    G.el.querySelector('#mn-continue')?.addEventListener('click', () => play(w.id));
    G.el.querySelector('#mn-next')?.addEventListener('click', () => play(next.id));
    G.el.querySelector('#mn-add').onclick = () => pickerOpen('');
    G.el.querySelector('#mn-nas').onclick = () => nasOpen();
    G.el.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => removeSource(b.dataset.rm));
    G.el.querySelectorAll('[data-cat]').forEach(b => b.onchange = () => setCategory(b.dataset.cat, b.value));
    G.el.querySelectorAll('[data-forget]').forEach(b => b.onclick = () => { try { localStorage.removeItem(LS_CANT + b.dataset.forget); } catch (_) { /* private window */ } shelf(); });
    wireRows();
    if (!q.matches(':focus') && G.q && mine) q.focus();
}

// The picture codecs this browser was said (🔁) not to show: every film of one
// gets a copy. Said here, with the way back.
function cantHtml() {
    let keys = [];
    try { keys = Object.keys(localStorage).filter(k => k.startsWith(LS_CANT) && localStorage.getItem(k) === '1'); } catch (_) { /* private window */ }
    if (!keys.length) return '';
    const esc = G.ctx.esc;
    return keys.map(k => k.slice(LS_CANT.length)).map(c =>
        `<p class="mn-note">This browser gets a copy of every ${esc(codecName(c))} film, because you said it shows no picture. <button type="button" class="mn-undo" data-forget="${esc(c)}">Try them as they are again</button></p>`).join('');
}

function paintList() {
    const el = G.el.querySelector('.mn-list');
    if (!el) return;
    el.innerHTML = rowsHtml(filtered()) || `<div class="mn-note">Nothing here matches.</div>`;
    wireRows();
}

function wireRows() {
    G.el.querySelectorAll('.mn-row[data-id]').forEach(row => { row.onclick = () => play(row.dataset.id); });
    G.el.querySelectorAll('.mn-row[data-show]').forEach(row => { row.onclick = () => { G.show = row.dataset.show; paintList(); G.el.querySelector('.mn-list')?.scrollTo(0, 0); }; });
    const back = G.el.querySelector('#mn-show-back');
    if (back) back.onclick = () => { G.show = null; paintList(); };
}

// ── adding films: a folder picked by walking to it, on the Sapphire machine
// (+ Folder) or on a device that has files (+ NAS: a share added under Devices) ──

const NO_NAS = 'No network share is set up yet. Add your NAS under System > Devices: + Add Device, then "Network share" (it comes with the Network shares plugin). Then press + NAS again.';

async function nasOpen() {
    const me = G;
    let d;
    try { d = await call('devices'); }
    catch (e) { if (G === me) say(e.message, true); return; }
    if (G !== me) return;
    if (!d.ready) { say('This Sapphire is too old to read network shares. Update it, then press + NAS again.', true); return; }
    if (!d.devices.length) { say(NO_NAS, false); return; }
    if (d.devices.length === 1) { pickerOpen('', d.devices[0].id); return; }
    G.picker = { choose: d.devices, err: '' };
    shelf();
}

async function pickerOpen(path, device) {
    const me = G;
    if (G.picker?.opening) return;                     // one folder at a time: a NAS answers in its own time
    if (G.picker) G.picker.opening = true; else say(device ? 'Asking the NAS…' : 'Opening…');
    try {
        const d = await call('browse?path=' + encodeURIComponent(path || '') + (device ? '&device=' + encodeURIComponent(device) : ''));
        if (G !== me) return;
        G.picker = { ...d, several: G.picker?.several || !!G.picker?.choose, err: '', said: G.picker?.said || '' };
        say('');
    } catch (e) {
        if (G !== me) return;
        if (!G.picker) { say(e.message, true); return; }
        G.picker.err = e.message; G.picker.opening = false;
    }
    shelf();
}

function pickerPaint() {
    const esc = G.ctx.esc, k = G.picker;
    const cancel = () => { G.picker = null; shelf(); };
    if (k.choose) {
        G.el.innerHTML = `
          <div class="mn"><div class="mn-shelf">
            <h2>🎬 Add from a NAS</h2>
            <div class="mn-pick">
              <div class="mn-pick-path">Which one holds the films?</div>
              <div class="mn-pick-list">${k.choose.map(d => `<div class="mn-dir" data-device="${esc(d.id)}">🗄️ ${esc(d.label)}</div>`).join('')}</div>
              <div class="mn-msg bad">${esc(k.err || '')}</div>
              <div class="mn-pick-bar"><button type="button" id="mn-pick-cancel">Cancel</button></div>
            </div>
          </div></div>`;
        G.el.querySelectorAll('.mn-dir').forEach(d => d.onclick = () => { d.classList.add('going'); pickerOpen('', d.dataset.device); });
        G.el.querySelector('#mn-pick-cancel').onclick = cancel;
        return;
    }
    const dev = k.device || '';
    const here = k.path ? `${k.videos} video file${k.videos === 1 ? '' : 's'} right here` : '';
    const where = dev ? `🗄️ ${k.label}${k.path ? ': ' + k.path : ': which share, then which folder?'}`
        : (k.path || 'The Sapphire machine: where are the films?');
    const up = k.path ? `<div class="mn-dir" data-path="${esc(k.parent || '')}">↑ up</div>`
        : (dev && k.several ? '<div class="mn-dir" data-back="1">↑ another NAS</div>' : '');
    G.el.innerHTML = `
      <div class="mn"><div class="mn-shelf">
        <h2>🎬 ${dev ? 'Add from a NAS' : 'Add a folder'}</h2>
        <div class="mn-pick">
          <div class="mn-pick-path">${esc(where)}</div>
          <div class="mn-pick-list">
            ${up}
            ${k.dirs.map(d => `<div class="mn-dir" data-path="${esc(d.path)}">📁 ${esc(d.name)}</div>`).join('') || '<div class="mn-note">No folders in here.</div>'}
            ${k.more ? `<div class="mn-note">…and ${k.more} more folders.</div>` : ''}
          </div>
          <div class="mn-msg bad">${esc(k.err || '')}</div>
          <div class="mn-pick-bar">
            <label class="mn-note" style="margin:0">It holds <select id="mn-pick-cat" class="mn-cat">${(G.cats || []).map(c => `<option value="${esc(c.id)}"${c.id === (k.said || k.category || 'movies') ? ' selected' : ''}>${esc(c.label)}</option>`).join('')}</select></label>
            <button type="button" class="go" id="mn-pick-add"${k.addable ? '' : ' disabled'}>Add this folder</button>
            <button type="button" id="mn-pick-cancel">Cancel</button>
            <span class="mn-note" style="margin:0">${esc(here)}${k.path ? ' · films in its sub-folders count too' : ''}</span>
          </div>
        </div>
      </div></div>`;
    G.el.querySelectorAll('.mn-dir').forEach(d => d.onclick = () => {
        if (d.dataset.back) { G.picker = null; nasOpen(); return; }
        if (!k.opening) d.classList.add('going');
        pickerOpen(d.dataset.path, dev);
    });
    G.el.querySelector('#mn-pick-cancel').onclick = cancel;
    const cat = G.el.querySelector('#mn-pick-cat');
    cat.onchange = () => { k.said = cat.value; };          // said by the person: kept while they walk on through folders
    G.el.querySelector('#mn-pick-add').onclick = async (ev) => {
        const me = G, btn = ev.currentTarget;
        btn.disabled = true; btn.textContent = 'Adding…';
        try {
            await send('POST', 'sources', dev ? { device: dev, path: k.path, category: cat.value } : { path: k.path, category: cat.value });
            if (G !== me) return;
            G.picker = null;
            G.busy = 'Reading the new folder…';          // the library's answer waits for a folder's whole walk, and six seconds for a NAS
            say(''); shelf(); scanWatch();
            await refresh();
            if (G === me) { G.busy = ''; shelf(); }
        } catch (e) { if (G === me && G.picker) { G.picker.err = e.message; shelf(); } }
    };
}

async function setCategory(id, category) {
    const me = G;
    try { await send('POST', 'sources/' + encodeURIComponent(id), { category }); }
    catch (e) { if (G === me) say(e.message, true); }
    if (G !== me) return;
    await refresh();
    if (G === me) shelf();
}

async function removeSource(id) {
    const me = G, src = G.sources.find(s => s.id === id);
    if (!src || !confirm(`Take "${src.label}" off the shelf? Its films stay where they are. What Sapphire kept for them goes: their copies, subtitle files you added, and what she heard.`)) return;
    try { await send('DELETE', 'sources/' + encodeURIComponent(id)); }
    catch (e) { if (G === me) say(e.message, true); }
    if (G !== me) return;
    await refresh();
    if (G === me) shelf();
}

// ── the film ─────────────────────────────────────────────────────────────────

function play(id) {
    if (!G || !id || P) return;
    const f = G.files.find(x => x.id === id)
        || (G.watching?.id === id ? { id, title: G.watching.title || 'the film' } : null);
    if (!f) return;
    const w = G.watching;
    if (G.cast && G.cast.id !== id) {                                // another film of this session is on a board: this one takes its place
        post(API + 'cast', { session: G.ctx.session() }, false, 'DELETE').catch(() => {});
        G.cast = null;
    }
    const startAt = G.cast ? G.cast.t : (w && w.id === id && !w.done && w.t > 5) ? w.t : 0;
    const began = (startAt > 0 && w && w.id === id && w.began) || Date.now();      // when this film was first started here: its token report counts from then
    G.msg = '';
    // controlsList: the player's own fullscreen button would fullscreen the bare
    // <video> and leave her caption, the talk button and these words behind.
    G.el.innerHTML = `
      <div class="mn"><div class="mn-stage" id="mn-stage" tabindex="0">
        <video id="mn-video" controls controlsList="nofullscreen" playsinline preload="metadata"></video>
        <div class="mn-tools">
          <button type="button" id="mn-voice" title="Her voice"></button>
          <button type="button" id="mn-talk" title="Hold and speak (or hold T): she gets your words with the frames of the last stretch">🎤</button>
          <button type="button" id="mn-cc" title="Subtitles: where her dialogue comes from, and a file of your own for this film">CC</button>
          <button type="button" id="mn-cast" style="display:none" title="Play this film on a board's screen, with its sound (a satellite with a glass)">📺</button>
          <button type="button" id="mn-copy" title="No picture, or no sound? Make a copy this browser can play">🔁</button>
          <button type="button" id="mn-full" title="Fullscreen (F)">⛶</button>
          <button type="button" id="mn-quit" title="Back to the shelf">⏏</button>
        </div>
        <div class="mn-cc" id="mn-cc-box"><p id="mn-cc-words"></p><button type="button" id="mn-cc-give">Add a subtitle file</button><button type="button" id="mn-cc-take" style="display:none">Remove my file</button><input type="file" id="mn-cc-file" accept=".srt,.vtt,.ass,.ssa,.txt" style="display:none"></div>
        <div class="mn-cc" id="mn-cast-box"></div>
        <div class="mn-onboard" id="mn-onboard">
          <div class="mn-ob-where">Playing on <b id="mn-ob-dev"></b></div>
          <div class="mn-ob-time" id="mn-ob-time"></div>
          <div class="mn-ob-row">
            <button type="button" data-do="back" title="Back 30 seconds">⏪ 30</button>
            <button type="button" data-do="toggle" id="mn-ob-toggle" title="Pause or play">Pause</button>
            <button type="button" data-do="fwd" title="Ahead 30 seconds">30 ⏩</button>
          </div>
          <div class="mn-ob-row"><button type="button" data-do="here">Back to this screen</button></div>
          <p class="mn-ob-tip">To talk to her there, tap the middle of the board's picture once and speak: the film pauses, she answers on the board, and it goes on.</p>
        </div>
        <div class="mn-talking" id="mn-talking">● listening</div>
        <div class="mn-say" id="mn-say"></div>
        <div class="mn-err" id="mn-err"></div>
        <button type="button" class="mn-fromstart" id="mn-fromstart">Watch from the start meanwhile</button>
        <button type="button" class="mn-fromstart" id="mn-again">Make the copy again</button>
        <button type="button" class="mn-fromstart" id="mn-nextep"></button>
        <div class="mn-ask" id="mn-ask"><button type="button" data-what="video">No picture</button><button type="button" data-what="audio">No sound</button></div>
      </div></div>`;
    const stage = G.el.querySelector('#mn-stage'), video = G.el.querySelector('#mn-video');
    const run = P = {
        id, title: f.title, stage, video, base: 1, ducked: false, talking: false,
        cast: G.cast && G.cast.id === id ? { ...G.cast } : null,       // on a board's glass: this page is its remote, the server plays it
        ended: false, listeners: [], timers: [], lastCheck: Date.now(), facts: null, subs: '', track: null,
        // startAt = where the film is going; arrived = it is playing from there. Until it has
        // arrived, where you ARE is startAt, whatever the <video> says (0, while it loads)
        lane: '', copy: null, hls: null, copyT: null, startAt, began, arrived: false, hold: 0, resumed: startAt > 0, lastT: 0, clean: 0,
        beating: false, beatT: null, sending: false, pressP: null, played: 0, sayT: null, seekT: null,
    };
    const on = (target, ev, fn) => { target.addEventListener(ev, fn); run.listeners.push([target, ev, fn]); };
    const every = (fn, ms) => run.timers.push(setInterval(fn, ms));

    // what the file is, as the server reads it, decides how it plays: as it is, or as a copy
    call('film/' + encodeURIComponent(id) + '?session=' + encodeURIComponent(G.ctx.session())).then(facts => {
        if (P !== run) return;
        run.facts = facts; run.subsName = facts.subs_name || ''; run.deaf = facts.deaf || ''; subsAre(run, facts.subs);
        if (facts.video?.hdr) tell('This film is made for an HDR screen. Its copy is not tone-mapped yet: the colours will look pale, to you and in her frames.', true, 15000);
        const no = lacks(run);
        // Its frames come out with their times out of order (eyes.shuffled_times): choppy in any player as it
        // is, and with its picture only copied. The picture is redone, which puts the times back.
        const shuffled = !!facts.video?.shuffled;
        if (shuffled) run.noCopyVideo = true;
        if (no.video || no.audio || shuffled) {
            const what = [no.video && `picture (${codecName(facts.video.codec)})`, no.audio && `sound (${codecName(facts.audio[0].codec)})`].filter(Boolean).join(' or ');
            startCopy(run, what ? `This browser can't play this film's ${what}.` : "This file's picture is stamped out of order, so it plays choppy as it is.");
        } else {
            startDirect(run);
            if (facts.video?.codec === 'hevc') tell('No picture? Press the 🔁 at the top right once: this browser then gets a copy of every H.265 film.', false, 14000);
        }
    }).catch((e) => {
        if (P !== run) return;
        // the server said why in words (a NAS that is not answering, a file that is no film): that is the answer.
        // No word at all (the request itself failed): try the film as it is.
        if (e?.message && !/^HTTP \d+$/.test(e.message) && !/fetch|load failed|network/i.test(e.message)) stageWord(run, e.message);
        else startDirect(run);
    });

    on(video, 'loadedmetadata', () => {
        if (run.lane !== 'direct') return;                           // a copy starts where its player was told to
        if (run.startAt && run.startAt < (video.duration || Infinity) - 10) video.currentTime = run.startAt;
        else run.startAt = 0;
        if (!run.cast) video.play().catch(() => stageWord(run, 'Press play to start the film.'));      // on a board: not here too
        info(run);
    });
    on(video, 'error', () => {
        const code = video.error?.code;
        if (run.lane === 'copy') return;                             // the copy's own player says what went wrong
        if (code === 3 || code === 4) {
            leavePlace(run);                                         // a decode error an hour in: the copy picks up there, not at 0:00
            // "can't open" (4) of a plain H.264 picture is the container (an mkv in Firefox or Safari), not the
            // picture: the copy that keeps the picture is made in seconds. A decode error (3) redoes the picture too.
            const v = run.facts?.video;
            if (!(code === 4 && v && v.codec === 'h264' && v.bits <= 8)) run.noCopyVideo = true;
            startCopy(run, "This browser can't open this file as it is.");
            return;
        }
        stageWord(run, code === 2 ? 'The stream broke off. Go back to the shelf and try again.' : 'The film did not load.');
    });
    on(video, 'playing', () => { arrive(run); if (run.waitWord) { run.waitWord = false; stageWord(run, ''); } });
    on(video, 'waiting', () => waitingForCopy(run));
    on(video, 'ended', () => onEnded(run));
    // the end of a film fires pause first: that one belongs to the credits
    on(video, 'pause', () => { if (!video.ended) checkpoint(run); info(run); beatSoon(run); });
    on(video, 'play', () => {
        if (run.cast) { video.pause(); return; }                     // the film is on a board: a media key or a headset button does not play it here as well
        run.ended = false; info(run); beatSoon(run);                 // playing again after the credits = watching again
    });
    on(video, 'seeked', () => seeked(run));
    on(video, 'volumechange', () => { if (!run.ducked) run.base = video.volume; });
    on(video, 'dblclick', (e) => { e.preventDefault(); fullscreen(run); });
    on(stage, 'keydown', (e) => keys(run, e));
    on(window, 'keyup', (e) => { if ((e.key || '').toLowerCase() === TALK_KEY && run.talking) stopTalking(run); });   // wherever the key comes up
    on(window, 'blur', () => { if (run.talking) stopTalking(run); });  // the key came up somewhere else
    on(document, 'visibilitychange', () => { if (document.hidden) checkpoint(run); });
    on(window, 'pagehide', () => { checkpoint(run, {}, true); if (!run.cast) sendBeat(null, true); });   // the tab is going: nothing is on here now (a film on a board plays on)
    const talk = stage.querySelector('#mn-talk');
    on(talk, 'pointerdown', (e) => { e.preventDefault(); startTalking(run); });
    for (const ev of ['pointerup', 'pointercancel', 'pointerleave']) on(talk, ev, () => { if (run.talking) stopTalking(run); });
    stage.querySelector('#mn-full').onclick = () => fullscreen(run);
    stage.querySelector('#mn-copy').onclick = () => { makeCopyInstead(run); stage.focus(); };
    // "from the start meanwhile": the place you were stays the saved one until the film has passed it
    stage.querySelector('#mn-fromstart').onclick = (e) => { run.hold = run.startAt; run.startAt = 0; e.target.classList.remove('on'); stageWord(run, 'From the start, then.'); stage.focus(); };
    stage.querySelector('#mn-again').onclick = (e) => { e.target.classList.remove('on'); copyAgain(run); stage.focus(); };
    stage.querySelectorAll('#mn-ask button').forEach(b => b.onclick = () => { stage.querySelector('#mn-ask').classList.remove('on'); makeCopyInstead(run, b.dataset.what); stage.focus(); });
    stage.querySelector('#mn-quit').onclick = async () => {
        if (run.cast) await castStop(run, false);                       // the shelf: the film leaves the board too
        teardown();
        if (G) { refresh().then(() => G && shelf()); }
    };
    const castBox = stage.querySelector('#mn-cast-box');
    stage.querySelector('#mn-cast').onclick = () => {
        const boards = G?.boards || [];
        if (run.cast) { castStop(run, true); return; }
        if (boards.length === 1) { castStart(run, boards[0].id); return; }
        castBox.innerHTML = '<p>Play this film on:</p>' + boards.map(b => `<button type="button" data-board="${G.ctx.esc(b.id)}">${G.ctx.esc(b.id)}</button>`).join('');
        castBox.querySelectorAll('[data-board]').forEach(b => b.onclick = () => { castBox.classList.remove('on'); castStart(run, b.dataset.board); });
        castBox.classList.toggle('on');
    };
    on(stage, 'pointerdown', (e) => { if (!e.target.closest?.('#mn-cast-box, #mn-cast')) castBox.classList.remove('on'); });
    stage.querySelectorAll('#mn-onboard [data-do]').forEach(b => b.onclick = () => { castPress(run, b.dataset.do); stage.focus(); });
    stage.querySelector('#mn-cast').style.display = (G.boards || []).length || run.cast ? '' : 'none';
    castPaint(run);
    stage.querySelector('#mn-voice').onclick = () => { roomVoice()?.click(); paintVoice(run); stage.focus(); };
    const ccBox = stage.querySelector('#mn-cc-box'), ccFile = stage.querySelector('#mn-cc-file');
    stage.querySelector('#mn-cc').onclick = () => { ccPaint(run); ccBox.classList.toggle('on'); stage.focus(); };
    on(stage, 'pointerdown', (e) => { if (!e.target.closest?.('#mn-cc-box, #mn-cc')) ccBox.classList.remove('on'); });   // it sat over the film until CC was pressed again
    stage.querySelector('#mn-cc-give').onclick = () => ccFile.click();
    stage.querySelector('#mn-cc-take').onclick = () => ccTake(run);
    ccFile.onchange = () => { const f = ccFile.files && ccFile.files[0]; ccFile.value = ''; if (f) ccGive(run, f); };
    typedLines(run);

    every(() => duckTick(run), 250);
    every(() => tick(run), 1000);
    every(() => sendBeat(run), BEAT_MS);
    try { G.ctx.film?.({ key: run.id, title: run.title }); } catch (_) { /* no host to tell */ }
    every(() => castPoll(run), 2000);
    paintVoice(run);
    if (voiceOff()) tell(G.ctx.beside
        ? 'Her voice is off in this browser, so her lines will only show as words: in the chat, and over the film in fullscreen.'
        : 'Her voice is off, so her lines will only show as words. The 🔇 at the top right turns it on.', false, 12000);
    stage.focus();
}

// Where you are in the film. Until the film is really playing from where it
// was told to start, that is where it is GOING: a <video> that is still
// loading says 0, and 0 saved over "1:10:00" is the place lost.
const placeOf = (run) => run.arrived ? (run.video.currentTime || 0) : (run.startAt || 0);

function arrive(run) {
    if (P !== run || run.arrived || !run.lane) return;
    const v = run.video;
    if (v.seeking || v.readyState < 2) return;
    if (run.startAt && v.currentTime < (run.target ?? run.startAt) - 2) return;      // still at 0, the jump not made yet
    run.arrived = true;
}

// The film is about to be loaded again another way (a copy, a copy made
// again): it goes on from where it is.
function leavePlace(run) {
    run.startAt = placeOf(run);
    run.arrived = false;
    run.target = null;
}

// The playhead has reached the end of what a copy has made so far: said on
// the stage (the room's own line above it is not on screen in fullscreen).
function waitingForCopy(run) {
    const c = run.copy;
    if (P !== run || run.lane !== 'copy' || !c || !c.attached || !run.arrived) return;      // not the first buffering
    if (run.video.currentTime < c.ready - 12) return;                // a stall inside what exists: the player's own business
    if (c.gone) {
        // the film has reached the end of a copy that stopped being made: now it is said on the stage, with the way on
        stageWord(run, c.gone);
        run.stage.querySelector('#mn-again')?.classList.add('on');
        return;
    }
    if (c.state !== 'running') return;
    run.waitWord = true;
    stageWord(run, `Waiting for the copy: it has reached ${clock(c.ready)}${c.speed ? ` and is being made at ${c.speed}x the film's speed` : ''}.`);
}

// Where her dialogue comes from, in the server's order: 'given' (a file you
// added for this film: CC), 'inside' (a text track in the file), 'file'
// (beside the film). Those go on screen as a <track> too. 'reading' = still
// being pulled out of the file (the beat says when). 'heard' = none of those,
// so she listens: speech-to-text on the film's sound. The rest = she watches
// blind, and `run.deaf` says why her ears are no help.
const SUBS_WORDS = {
    given: (run) => `Her dialogue comes from the subtitle file you added${run.subsName ? ` (${run.subsName})` : ''}.`,
    inside: () => 'Her dialogue comes from the subtitles inside the file.',
    file: () => 'Her dialogue comes from the subtitle file beside the film.',
    reading: () => 'The subtitles inside the file are still being read.',
    unread: () => "This film's subtitles could not be read just now (its disk or NAS did not answer). It is tried again by itself.",
    heard: (run) => 'This film has no subtitles she can read, so she is listening to it: speech-to-text on its sound. Names and odd words may come out wrong. A subtitle file is better if you have one.'
        + (run.deaf ? ` Right now she cannot hear it (${run.deaf}); it is tried again by itself.` : ''),
    pictures: (run) => `This film's subtitles are pictures (a Blu-ray's own), which she can't read${run.deaf ? `, and she can't listen either: ${run.deaf}` : ''}. She is going by the picture alone.`,
    none: (run) => `No subtitles for this film, inside it or beside it${run.deaf ? `, and she can't listen either: ${run.deaf}` : ''}. She is going by the picture alone.`,
};

function ccPaint(run) {
    const box = run.stage.querySelector('#mn-cc-box');
    if (!box) return;
    box.querySelector('#mn-cc-words').textContent = (SUBS_WORDS[run.subs] || (() => 'Looking for this film\'s subtitles.'))(run);
    box.querySelector('#mn-cc-take').style.display = run.subs === 'given' ? '' : 'none';
}

function ccTrackOff(run) {
    if (run.track) { try { run.track.remove(); } catch (_) { /* gone */ } run.track = null; }
    run.subs = null;
}

async function ccGive(run, file) {
    try {
        if (file.size > 4 * 1024 * 1024) throw new Error('That file is too big to be subtitles (over 4 MB).');
        const bytes = new Uint8Array(await file.arrayBuffer());
        // UTF-16 by its BOM (Notepad's "Unicode"), else UTF-8, else Windows-1252: what subtitle files are saved as
        let text;
        if (bytes[0] === 0xFF && bytes[1] === 0xFE) text = new TextDecoder('utf-16le').decode(bytes);
        else if (bytes[0] === 0xFE && bytes[1] === 0xFF) text = new TextDecoder('utf-16be').decode(bytes);
        else { try { text = new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch (_) { text = new TextDecoder('windows-1252').decode(bytes); } }
        const res = await post(API + 'subs/' + encodeURIComponent(run.id), { name: file.name, text });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || ('HTTP ' + res.status));
        if (P !== run) return;
        ccTrackOff(run); run.subsName = d.subs_name || file.name; subsAre(run, 'given'); ccPaint(run);
        run.stage.querySelector('#mn-cc-box')?.classList.remove('on');
        tell(`${d.lines} subtitle lines added for this film. She reads those from here on.`, false, 9000);
    } catch (e) { if (P === run) tell(`That subtitle file was not added: ${e.message}`, true, 12000); }
}

async function ccTake(run) {
    try {
        const res = await post(API + 'subs/' + encodeURIComponent(run.id) + '?session=' + encodeURIComponent(G.ctx.session()), {}, false, 'DELETE');
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || ('HTTP ' + res.status));
        if (P !== run) return;
        if ('deaf' in d) run.deaf = d.deaf || '';
        ccTrackOff(run); run.subsName = ''; subsAre(run, d.subs); ccPaint(run);
    } catch (e) { if (P === run) tell(`Your subtitle file was not removed: ${e.message}`, true, 12000); }
}

function subsAre(run, state) {
    if (P !== run || !state || state === run.subs) return;
    run.subs = state;
    ccPaint(run);
    const told = run.subsTold = run.subsTold || {};                  // each said once a film: a NAS in a bad way flips between them
    if (state === 'file' || state === 'inside' || state === 'given') {
        // the words on screen are the ones SHE reads: a track made for the file beside the film is not
        // kept when the ones inside it have been read, or when your own file was written over
        if (run.track) { try { run.track.remove(); } catch (_) { /* gone */ } run.track = null; }
        const track = document.createElement('track');
        track.kind = 'subtitles'; track.label = 'Subtitles'; track.srclang = 'en'; track.default = true;
        track.src = API + 'subs/' + encodeURIComponent(run.id) + '?v=' + Date.now();     // a file given a moment ago, not the one before it
        run.video.appendChild(track);
        run.track = track;
        try { track.track.mode = 'showing'; } catch (_) { /* no text track support */ }
        // "Subtitles off" in the player's own menu disables the track; hidden draws nothing and is the same to you
        const keep = () => { try { if (track.track.mode === 'disabled') track.track.mode = 'hidden'; } catch (_) { /* gone */ } };
        run.video.textTracks.addEventListener('change', keep);
        run.listeners.push([run.video.textTracks, 'change', keep]);
    }
    else if (told[state]) return;
    else if (state === 'heard') { told.heard = 1; tell('No subtitles for this film, so she is listening to it (speech-to-text on its sound). CC, top right, takes a subtitle file if you have one.', false, 12000); }
    else if (state === 'pictures' || state === 'none') { told[state] = 1; tell(SUBS_WORDS[state](run) + ' CC, top right, takes a subtitle file for it.', true, 16000); }
    else if (state === 'unread') { told.unread = 1; tell(SUBS_WORDS.unread(), true, 12000); }
}

// ── direct, or a copy ────────────────────────────────────────────────────────
// A film this browser plays as it is streams straight from its file. One it
// can't (H.265 picture, AC3 or DTS sound, a container it doesn't open) gets a
// copy made on the Sapphire machine (copies.py) and plays that through hls.js
// while the copy is still being made. A codec the browser CLAIMS to play and
// then shows nothing of is remembered here (LS_CANT), so the next such film
// goes straight to a copy.

const cantKey = (codec) => LS_CANT + codec;

// What of this file the browser can't play: {video, audio} (true = can't).
function lacks(run) {
    const v = run.facts?.video, a = (run.facts?.audio || [])[0];
    return {
        video: !!v && (load(cantKey(v.codec)) === '1' || !canVideo(run.video, v)),
        audio: !!a && !AUDIO_OK.has(a.codec),
    };
}

function canVideo(video, v) {
    const ask = (codecs) => !!video.canPlayType(`video/mp4; codecs="${codecs}"`);
    if (v.codec === 'h264') return v.bits <= 8;                       // 10-bit H.264 (anime encodes) decodes almost nowhere
    if (v.codec === 'vp8') return true;
    if (v.codec === 'hevc') return ask(v.bits > 8 ? 'hvc1.2.4.L120.90' : 'hvc1.1.6.L120.90');
    if (v.codec === 'vp9') return !!video.canPlayType('video/webm; codecs="vp9"');
    if (v.codec === 'av1') return ask('av01.0.08M.08');
    return false;
}

const codecName = (c) => NAMES[c] || String(c || '').toUpperCase();

function startDirect(run) {
    run.lane = 'direct';
    run.video.src = API + 'video/' + encodeURIComponent(run.id);
}

// Make (or find) the copy and play it. `why` is said while the first pieces are made.
async function startCopy(run, why, again = false) {
    if (P !== run || (run.lane === 'copy' && !again)) return;
    run.stage.querySelector('#mn-again')?.classList.remove('on');
    const v = run.facts?.video;
    const copyVideo = !!v && v.codec === 'h264' && v.bits <= 8 && !run.noCopyVideo;
    run.lane = 'copy';
    run.copy = { kind: copyVideo ? 'c' : 't', state: 'running', ready: 0, total: 0, speed: null, attached: false };
    paintTools(run);
    try { run.hls?.destroy(); } catch (_) { /* never attached */ }
    run.hls = null;
    try { run.video.pause(); run.video.removeAttribute('src'); run.video.load(); } catch (_) { /* nothing loaded */ }
    stageWord(run, `${why} Making a copy this browser can play: the film starts in a few seconds.`);
    try {
        copyIs(run, await send('POST', 'prepare', { id: run.id, copy_video: copyVideo }));
    } catch (e) { copyIs(run, { state: 'failed', error: e.message }); }
    // asked often until the film is on, then now and then until the copy is whole
    const ask = async () => {
        if (P !== run || !run.copy || run.copy.state !== 'running') return;
        try { copyIs(run, await call(`copy/${run.copy.kind}/${encodeURIComponent(run.id)}`)); } catch (_) { /* the next one */ }
        if (P === run && run.copy?.state === 'running') run.copyT = setTimeout(ask, run.copy.attached ? 4000 : 1200);
    };
    clearTimeout(run.copyT);
    run.copyT = setTimeout(ask, 1200);
}

// The copy's state, as the server gives it: start playing once enough of it
// exists, stop asking once it is whole, say so when it failed.
function copyIs(run, st) {
    if (P !== run || !run.copy || !st) return;
    const c = run.copy;
    Object.assign(c, { state: st.state, ready: st.ready_to || 0, total: st.total || c.total, speed: st.speed ?? c.speed });
    if (st.state === 'failed' || st.state === 'none') {              // none = ended behind our back (a restart, another film)
        clearTimeout(run.copyT);
        const words = st.state === 'failed' ? `The copy could not be made: ${st.error || 'no reason was given'}`
            : 'This copy is no longer being made (Sapphire restarted, or another film took its place).';
        run.stage.querySelector('#mn-fromstart')?.classList.remove('on');
        if (c.attached && run.arrived && run.video.currentTime < c.ready - 12) {
            // What was made is still playing. Said in passing, not laid over the middle of the picture for
            // the rest of the night; the stage says it, with "Make the copy again", when the film gets there.
            if (!c.gone) tell(`${words} The film plays on to ${clock(c.ready)}.`, true, 15000);
            c.gone = words;
            return;
        }
        stageWord(run, words);
        run.stage.querySelector('#mn-again')?.classList.add('on');
        return;
    }
    if (st.state === 'done') clearTimeout(run.copyT);
    if (st.playable && !c.attached) {
        // A copy is made from the film's start. Continuing at 1:10:00 waits until it has got there
        // (or the person says "from the start"): playing 0:40 meanwhile would save 0:40 as where they are.
        const owed = run.startAt || 0;
        if (!owed || st.state === 'done' || c.ready >= owed + 10) {
            c.attached = true;
            run.stage.querySelector('#mn-fromstart')?.classList.remove('on');
            attachHls(run, API + st.playlist);
        } else {
            stageWord(run, `Getting to where you were (${clock(owed)}): the copy has reached ${clock(c.ready)}${c.speed ? `, at ${c.speed}x` : ''}.`);
            run.stage.querySelector('#mn-fromstart')?.classList.add('on');
        }
    }
    info(run);
}

// The copy failed, was displaced, or its player gave up: made (or found)
// again, and the film goes on from where it was.
function copyAgain(run, why = 'Making the copy again.') {
    if (P !== run) return;
    leavePlace(run);
    run.hlsMedia = 0; run.hlsRetries = 0;
    startCopy(run, why, true);
}

let hlsLoading = null;
function loadHls() {
    if (window.Hls) return Promise.resolve(window.Hls);
    hlsLoading = hlsLoading || new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = new URL('./hls.light.min.js', import.meta.url).href;
        s.onload = () => resolve(window.Hls);
        s.onerror = () => { hlsLoading = null; reject(new Error('the player for copies did not load')); };
        document.head.appendChild(s);
    });
    return hlsLoading;
}

async function attachHls(run, url) {
    let Hls;
    try { Hls = await loadHls(); } catch (e) { stageWord(run, e.message); return; }
    if (P !== run) return;
    const v = run.video;
    const done = run.copy.state === 'done';
    const from = Math.max(0, Math.min(run.startAt || 0, done ? Infinity : (run.copy.ready || 0) - 8));
    run.target = from;
    if (from < (run.startAt || 0) - 2) run.own = true;               // the board's own step back (the copy is not that far): the server is told it is no skip of the person's
    const begin = () => { if (!run.cast) v.play().catch(() => stageWord(run, 'Press play to start the film.')); };
    if (!Hls || !Hls.isSupported()) {
        // an iPhone before iOS 17 has no Media Source and plays HLS by itself
        if (!v.canPlayType('application/vnd.apple.mpegurl')) { stageWord(run, "This browser can't play copies either (no Media Source support)."); return; }
        stageWord(run, '');
        const there = () => { v.removeEventListener('loadedmetadata', there); if (P !== run) return; if (from) v.currentTime = from; begin(); info(run); };
        v.addEventListener('loadedmetadata', there);
        run.listeners.push([v, 'loadedmetadata', there]);
        v.src = url;
        return;
    }
    stageWord(run, '');
    // a copy still being made is a playlist that grows: start where WE say, not at its newest end
    const hls = run.hls = new Hls({ enableWorker: false, startPosition: from, maxBufferLength: 30, backBufferLength: 90 });
    hls.on(Hls.Events.MANIFEST_PARSED, () => { if (P === run) { begin(); info(run); } });
    hls.on(Hls.Events.ERROR, (_ev, d) => {
        if (!d?.fatal || P !== run || run.hls !== hls) return;
        console.warn('[MOVIE] copy player', d.type, d.details);
        run.clean = 0;
        const gone = run.copy && (run.copy.state === 'failed' || run.copy.state === 'none');     // the copy itself is no more: said by copyIs
        if (gone) return;
        if (d.type === Hls.ErrorTypes.MEDIA_ERROR) {
            // the usual ladder: recover; recover with the sound's codec swapped; then a new player where the film is
            const n = run.hlsMedia = (run.hlsMedia || 0) + 1;
            if (n === 1) { hls.recoverMediaError(); return; }
            if (n === 2) { try { hls.swapAudioCodec?.(); } catch (_) { /* not in this build */ } hls.recoverMediaError(); return; }
            if (n === 3) { leavePlace(run); try { hls.destroy(); } catch (_) { /* gone */ } run.hls = null; attachHls(run, url); return; }
            // a copy that kept the file's own picture and still will not play: the picture is redone too
            if (run.copy.kind === 'c' && !run.noCopyVideo) { run.noCopyVideo = true; copyAgain(run, "This browser can't play this film's picture as it is."); return; }
        } else if (d.type === Hls.ErrorTypes.NETWORK_ERROR && (run.hlsRetries = (run.hlsRetries || 0) + 1) <= 5) {
            setTimeout(() => { if (P === run && run.hls === hls) hls.startLoad(); }, 1500);
            return;
        }
        stageWord(run, `The copy stopped playing (${d.details || d.type}).`);
        run.stage.querySelector('#mn-again')?.classList.add('on');
    });
    hls.loadSource(url);
    hls.attachMedia(v);
}

// The person says the film isn't showing or sounding (🔁), or the board saw
// nothing decoded: whatever this browser claimed, it can't play this. Remembered.
function makeCopyInstead(run, what) {
    if (P !== run || run.lane === 'copy') return;
    const v = run.facts?.video, a = (run.facts?.audio || [])[0], el = run.video;
    if (!what) {
        // the 🔁 does not say which. A browser that counts what it decoded tells us: no sound decoded with a
        // picture on screen is the sound, anything else the picture. One that does not count (Firefox) is asked:
        // a wrong guess of "picture" would mark every film of this codec for a copy.
        if (v && a && !('webkitAudioDecodedByteCount' in el)) {
            const ask = run.stage.querySelector('#mn-ask');
            ask?.classList.add('on');
            setTimeout(() => ask?.classList.remove('on'), 15000);
            return;
        }
        what = (el.videoWidth && a && !el.muted && el.webkitAudioDecodedByteCount === 0) ? 'audio' : 'video';
    }
    if (what === 'video' && v) {
        // plain H.264 plays everywhere: a film of it that shows nothing is this file's trouble, not the browser's
        if (v.codec === 'h264' && v.bits <= 8) run.noCopyVideo = true;
        else store(cantKey(v.codec), '1');           // undone from the shelf
    }
    leavePlace(run);
    startCopy(run, what === 'audio' ? "This browser isn't playing this film's sound." : "This browser isn't showing this film's picture.");
}

// Words in the middle of the stage: what is happening instead of a film.
function stageWord(run, text) {
    const el = run.stage.querySelector('#mn-err');
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('on', !!text);
}

function paintTools(run) {
    const b = run.stage.querySelector('#mn-copy');
    if (b) b.style.display = run.lane === 'copy' ? 'none' : '';
}

// How long the film is: the file's own word (a copy still being made is shorter).
const lengthOf = (run) => run.facts?.duration || run.video.duration || 0;

function info(run) {
    if (P !== run || !G) return;
    const v = run.video;
    const c = run.copy, len = lengthOf(run);
    if (run.cast) {
        const k = run.cast;
        G.ctx.stageInfo(`${G.ctx.esc(run.title)} · ${clock(k.t)}${len ? ' / ' + clock(len) : ''} · on ${G.ctx.esc(k.device)}${k.ended ? ' · ended' : k.paused ? ' · paused' : ''}`);
        return;
    }
    const copy = c && c.state === 'running' ? ` · copy ready to ${clock(c.ready)}${c.speed ? ` (${c.speed}x)` : ''}` : '';
    G.ctx.stageInfo(`${G.ctx.esc(run.title)} · ${clock(v.currentTime)}${len ? ' / ' + clock(len) : ''}${v.paused && !run.ended ? ' · paused' : ''}${copy}`);
}

function tick(run) {
    if (P !== run) return;
    const v = run.video;
    paintVoice(run);
    if (v.paused || run.ended) return;
    if (Math.floor(v.currentTime) % 5 === 0) info(run);
    if (Date.now() - run.lastCheck > CHECKPOINT_S * 1000) checkpoint(run);
    // Chromium plays a file whose sound or picture it can't decode as half a film, with no error:
    // eight seconds of film gone by with nothing decoded, it gets a copy (seconds spent loading are not counted)
    const moved = v.currentTime > run.lastT + 0.4;
    run.lastT = v.currentTime;
    arrive(run);
    if (moved && ++run.clean > 60) { run.hlsMedia = 0; run.hlsRetries = 0; }      // a minute of film with no trouble
    if (moved && ++run.played === 8 && run.lane === 'direct') {
        // frames actually decoded: the size is known from the file's header whether or not a frame ever comes
        const frames = v.getVideoPlaybackQuality?.().totalVideoFrames;
        if ((frames === 0 || (frames == null && !v.videoWidth)) && run.facts?.video) makeCopyInstead(run, 'video');
        else if (!v.muted && 'webkitAudioDecodedByteCount' in v && v.webkitAudioDecodedByteCount === 0 && (run.facts?.audio || []).length) makeCopyInstead(run, 'audio');
    }
}

function keys(run, e) {
    if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
    const k = (e.key || '').toLowerCase();                           // a key event made by autofill has no key
    if (k === TALK_KEY) { if (!e.repeat && !run.talking) startTalking(run); e.preventDefault(); return; }
    const v = run.video;
    if (run.cast) {                                                  // on a board: the same keys work its film
        if (k === ' ') castPress(run, 'toggle');
        else if (k === 'arrowleft') castDo(run, 'seek', { to: '-10' });
        else if (k === 'arrowright') castDo(run, 'seek', { to: '+10' });
        else return;
        e.preventDefault();
        return;
    }
    if (e.target === run.video && k !== 'f') return;                 // the player's own keys do the rest when it has focus (it has no F: its fullscreen is off)
    if (k === ' ') { v.paused ? v.play().catch(() => {}) : v.pause(); }
    else if (k === 'arrowleft') v.currentTime = Math.max(0, v.currentTime - 10);
    else if (k === 'arrowright') v.currentTime = Math.min(v.duration || Infinity, v.currentTime + 10);   // a copy being made: as far as it has got
    else if (k === 'f') fullscreen(run);
    else if (k === 'm') v.muted = !v.muted;
    else return;
    e.preventDefault();
}

function fullscreen(run) {
    // The column, not the stage: her caption (the room's subtitle) lives
    // beside the stage in it and must stay on screen in fullscreen.
    const col = G?.ctx.root()?.querySelector('.gr-stagecol') || run.stage;
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    else col.requestFullscreen?.().catch(() => {});
    run.stage.focus();
}

// A jump. One checkpoint and one beat when the scrubbing stops: a held arrow
// key posted one per step and filled the room's meter.
function seeked(run) {
    if (P !== run) return;
    const v = run.video;
    if (!run.arrived && run.lane && v.readyState >= 1 && Math.abs(v.currentTime - (run.target ?? run.startAt ?? 0)) > 3) {
        // The person moved the film before it had got to where it was going (Continue at 1:15:00, the
        // browser wants a press on play, and they scrub back ten minutes). Where they put it is where it
        // is: it used to stay "going to 1:15:00" until the playhead passed that, with her clock stopped,
        // nothing saved, and her frames taken from ahead of the person.
        run.startAt = v.currentTime; run.target = null; run.hold = 0;
        arrive(run);
    }
    info(run);
    clearTimeout(run.seekT);
    run.seekT = setTimeout(() => { if (P === run) { checkpoint(run); sendBeat(run); } }, 1500);
}

// Where you are, as a silent verb on the session: the shelf offers to
// continue from it, in this session, tomorrow too. `done` = the credits.
function checkpoint(run, extra = {}, leaving = false) {
    if (!G || !run.video || (run.ended && !extra.done)) return;      // after the credits only the credits' own mark is kept
    if (!extra.done && !run.cast) {
        // not playing from its place yet (still loading, a copy not there, an error): where you WERE stays what is saved
        if (!run.arrived) return;
        // watching "from the start meanwhile": the place you were is kept until the film has passed it
        if (run.hold && run.video.currentTime < run.hold) return;
        // another film opened for a moment (a misclick) does not take the place of the one you were in
        if (!run.resumed && run.played < FIRST_SAVE_S && G.watching?.id && G.watching.id !== run.id && !G.watching.done) return;
    }
    const v = run.video, dur = Math.floor(lengthOf(run));
    const args = { id: run.id, title: run.title, t: Math.floor((run.cast ? run.cast.t : v.currentTime) || 0), dur, began: run.began, ...extra };
    // left during the credits: seen, not "continue at 1:52:00" for ever
    if (!args.done && dur > 600 && args.t > dur - Math.max(60, Math.min(300, dur * 0.04))) { args.done = true; args.t = 0; }
    run.lastCheck = Date.now();
    G.watching = { ...args, done: !!args.done };
    if (G.ctx.checkpoint) { try { G.ctx.checkpoint(args, leaving); } catch (_) { /* the next one */ } return; }
    post(`/api/plugin/game-room/play/${GAME}/act`, { action: '_at', args, session: G.ctx.session() }, leaving).catch(() => {});
}

// ── what a film cost in tokens: a best-effort report at the credits (Krem, 2026-12-31) ──
// Summed from the session's own rows: every reply of hers carries what its model calls used, and the three
// kinds are three prices (new input, input the provider read from its cache, output). Counted from the moment
// this film was first started in this session. Best effort: a provider that sends no usage is said, not
// guessed; her turns in another session, and whatever a board or a tool spent elsewhere, are not in it.
const tok = (n) => n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n);
const num = (v) => (typeof v === 'number' && isFinite(v) && v > 0) ? v : 0;

async function tokenReport(since) {
    const r = await fetch('/api/history?chat=' + encodeURIComponent(G.ctx.session()));
    if (!r.ok) return '';
    const rows = (await r.json()).messages || [];
    let fresh = 0, cached = 0, wrote = 0, out = 0, turns = 0, blind = 0;
    for (const m of rows) {
        if (m.role !== 'assistant' || !(Date.parse(m.timestamp || '') >= since - 2000)) continue;
        if (G.ctx.beside && !m.activity) continue;          // her main chat: a reminder's reply, another device's, are not this film's
        const meta = m.metadata || {}, t = meta.tokens || null, whole = meta.turn && num(meta.turn.calls) > 0 ? meta.turn : null;
        if (!t && !whole) continue;                         // not a reply of a model (the room's own lines)
        turns++;
        if (t?.estimated && !whole) { blind++; continue; }  // the provider sent no count for it
        fresh += whole ? num(whole.prompt) : num(t.prompt);
        cached += whole ? num(whole.cache_read) : num(t.cache_read_tokens);
        wrote += whole ? num(whole.cache_write) : num(t.cache_write_tokens);
        out += whole ? num(whole.completion) : num(t.content);
    }
    if (!turns) return '';
    if (!(fresh + cached + wrote + out)) return 'No token counts came with her replies for this film (the provider did not send any).';
    const all = fresh + cached + wrote;
    return `This film in tokens: ${tok(all)} in (${tok(fresh)} new, ${tok(cached)} read from cache${wrote ? ', ' + tok(wrote) + ' written to cache' : ''}) and ${tok(out)} out, over ${turns} of her replies.`
        + (blind ? ` ${blind} of them came with no count.` : '');
}

// The credits: the next beat says so, and the server gives her the moment.
function onEnded(run) {
    if (P !== run || !G) return;
    run.ended = true;
    info(run);
    checkpoint(run, { t: 0, done: true });
    sendBeat(run);
    // what it cost, once her credits line has had a moment to come (it is one of the film's replies)
    const me = G;
    setTimeout(() => tokenReport(run.began).then((text) => {
        if (!text || G !== me) return;
        console.log('[MOVIE] ' + text);
        G.msg = text; G.bad = false;                       // it stays on the shelf, under the list
        if (P === run) tell(text, false, 120000);
        else if (!P && !G.picker) shelf();                 // already back on the shelf: said there now
    }).catch(() => {}), 45000);
    // an episode's credits: the one after it is a click away (in the browser; a film on a board goes on from the shelf)
    const nx = run.cast ? null : nextEpisode(run.id), btn = run.stage.querySelector('#mn-nextep');
    if (nx && btn) {
        btn.textContent = '▶ Next episode: ' + nx.title;
        btn.classList.add('on');
        btn.onclick = () => { teardown(); play(nx.id); };
    }
}

function teardown() {
    const run = P;
    if (!run) return;
    P = null;
    if (!run.ended) checkpoint(run, {}, true);
    for (const t of run.timers) clearInterval(t);
    clearTimeout(run.sayT); clearTimeout(run.seekT); clearTimeout(run.beatT); clearTimeout(run.copyT);
    try { run.hls?.destroy(); } catch (_) { /* already gone */ }
    for (const [t, ev, fn] of run.listeners) t.removeEventListener(ev, fn);
    run.typedOff?.();
    if (run.talking) stopTalking(run, true);
    try { run.video.pause(); run.video.removeAttribute('src'); run.video.load(); } catch (_) { /* already gone */ }
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    if (run.cast && G?.ctx.beside) post(API + 'cast', { session: G.ctx.session() }, true, 'DELETE').catch(() => {});   // (in the room it plays on: the room is its remote again when opened)
    sendBeat(null, true);                         // the shelf: the server knows no film is on
    try { G?.ctx.film?.(null); } catch (_) { /* no host to tell */ }
}

// ── the beat ─────────────────────────────────────────────────────────────────
// Where the film is, to the server: every BEAT_MS while a film is on the
// stage, and at once on play, pause, a jump and the credits. `run` null = the
// shelf. The server holds her clock by these; a board that died stops
// sending them, and a film nobody reports is one she says nothing about.

async function sendBeat(run, leaving = false) {
    if (!G || (run && P !== run)) return;
    if (run && run.cast) return;                                     // on a board: the server's own player says where the film is
    if (run && run.beating) { run.beatAgain = true; return; }        // a pause or a held T while a beat is out: sent right after it, not dropped
    const v = run?.video;
    const body = run
        ? { session: G.ctx.session(), board: BOARD, n: ++beatN, id: run.id, t: placeOf(run), dur: lengthOf(run),
            paused: v.paused || !run.arrived || run.talking || run.sending, ended: run.ended }
        : { session: G.ctx.session(), board: BOARD, n: ++beatN, id: '' };
    if (run && run.own && run.arrived) { body.own = true; run.own = false; }     // the first beat from where the board itself put the film
    if (run && run.did) body.did = run.did;                                      // what she asked of the player and it has done
    if (run) run.beating = true;
    const stop = new AbortController(), clockT = setTimeout(() => stop.abort(), 8000);      // a server that sits on one beat does not stop the rest
    try {
        const res = await post(API + 'beat', body, leaving, 'POST', leaving ? undefined : stop.signal);
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.clock && G) G.ctx.clock?.(d.clock);          // her clock as the server just left it: the room's pill
        if (res.ok && d.open && G && !leaving) openAsked(d.open);    // a film she asked for (the bus word was missed, or this board just opened)
        if (run && P === run && res.ok) {
            const deafWas = run.deaf || '';
            if ('deaf' in d) run.deaf = d.deaf || '';
            subsAre(run, d.subs);
            // by ear, and the engine just failed: said once, not left for her to find out at her next line
            if (d.subs === 'heard' && run.deaf && run.deaf !== deafWas) tell(`She cannot hear the film right now (${run.deaf}). It is tried again by itself.`, true);
            if (d.do) doThese(d.do);
            restIs(run, !!d.rest);
        }
    } catch (_) { /* the next one */ }
    finally {
        clearTimeout(clockT);
        if (run) {
            run.beating = false;
            if (run.beatAgain && P === run) { run.beatAgain = false; sendBeat(run); }
        }
    }
}

// Beside a chat, a film nobody has played or talked over for half an hour is at REST (watch.py): the
// chat is a plain chat again, with the film still on its board. The board lets go as well: the column's
// own hold of the film, and the frames a typed line carries. Playing it takes it all up again.
function restIs(run, rest) {
    if (!!run.rest === rest) return;
    run.rest = rest;
    try { G?.ctx.film?.(rest ? null : { key: run.id, title: run.title }); } catch (_) { /* no host to tell */ }
}

// ── the film on a board ──────────────────────────────────────────────────────
// 📺 puts the film on a satellite's screen with its sound (cast.py on the
// server: the server is the player, the board is lent to the film). This page
// is then the remote: the player here rests, the server's own beats say where
// the film is, and the buttons ask the server (cast/do). "Back to this screen"
// brings it back to where the board was. Leaving the ROOM leaves the film on
// the board; the shelf button (⏏) takes it off.

// What is on a board for this session, and the boards there are. null = the server did not answer:
// that is NOT "nothing is on a board" (one failed poll took the page out of remote mode while the
// film played on, and "press play here" then doubled it, scouts 2026-12-30).
async function castState() {
    if (!G) return null;
    const stop = new AbortController(), t = setTimeout(() => stop.abort(), 8000);
    try {
        const r = await fetch(`${API}cast?session=${encodeURIComponent(G.ctx.session())}`, { credentials: 'same-origin', signal: stop.signal });
        return r.ok ? await r.json() : null;
    } catch (_) { return null; }
    finally { clearTimeout(t); }
}

function castPaint(run) {
    if (P !== run) return;
    const k = run.cast, box = run.stage.querySelector('#mn-onboard'), btn = run.stage.querySelector('#mn-cast');
    box.classList.toggle('on', !!k);
    btn.classList.toggle('on', !!k);
    btn.title = k ? 'Bring the film back to this screen' : "Play this film on a board's screen, with its sound (a satellite with a glass)";
    for (const id of ['#mn-talk', '#mn-copy', '#mn-full', '#mn-voice']) { const b = run.stage.querySelector(id); if (b) b.style.visibility = k ? 'hidden' : ''; }
    if (!k) return;
    const len = lengthOf(run) || k.dur || 0;
    run.stage.querySelector('#mn-ob-dev').textContent = k.device;
    run.stage.querySelector('#mn-ob-time').textContent = `${clock(k.t)}${len ? ' / ' + clock(len) : ''}${k.ended ? ' · ended' : k.paused ? ' · paused' : ''}`;
    run.stage.querySelector('#mn-ob-toggle').textContent = k.paused || k.ended ? '▶ Play' : 'Pause';
    info(run);
}

async function castStart(run, device) {
    if (P !== run || run.cast || run.casting) return;
    const v = run.video, t = placeOf(run), was = !v.paused;
    run.casting = true;
    v.pause();
    try {
        const res = await post(API + 'cast', { session: G.ctx.session(), device, id: run.id, t });
        const d = await res.json().catch(() => ({}));
        if (P !== run) {                                             // the film was put away while the board was being asked: it comes off the board too
            if (res.ok && d.ok && G) post(API + 'cast', { session: G.ctx.session() }, false, 'DELETE').catch(() => {});
            return;
        }
        if (!res.ok || !d.ok) {
            tell(d.error || `The film could not be put on ${device}.`, true);
            if (was) v.play().catch(() => {});
            return;
        }
        run.cast = { device, t, dur: lengthOf(run), paused: false, ended: false, ...(d.cast || {}) };
        run.castSaved = Date.now();
        castPaint(run);
    } catch (e) {
        if (P === run) { tell(`The film could not be put on ${device}.`, true); if (was) v.play().catch(() => {}); }
    } finally { run.casting = false; }
}

// The film comes off the board. `here`: it goes on in this browser from where the board was.
async function castStop(run, here) {
    const k = run.cast;
    if (!k || run.stopping) return;
    run.stopping = true;                                             // the poll does not read our own stop as "taken off elsewhere"
    let t = k.t;
    try {
        const res = await post(API + 'cast', { session: G.ctx.session() }, false, 'DELETE');
        const d = await res.json().catch(() => ({}));
        if (typeof d.t === 'number') t = d.t;
    } catch (_) { /* the server lost it already: the last place this page heard */ }
    finally { run.stopping = false; }
    if (P !== run || !run.cast) return;
    castLeft(run, t, here);
}

function castLeft(run, t, play) {
    const v = run.video, k = run.cast, len = lengthOf(run) || k?.dur || 0;
    if (k) { k.t = t; checkpoint(run); }                             // where the board was, saved before the page stops being its remote
    run.cast = null;
    if (G) G.cast = null;
    castPaint(run);
    if (k?.ended || (len && t >= len - 1)) {                         // it ended on the board: seen, and not played again from the top here
        run.ended = true;
        info(run);
        checkpoint(run, { t: 0, done: true });
        sendBeat(run);
        return;
    }
    run.startAt = run.target = t;
    run.own = true;                                                  // the board's place taken over: no skip of the person's
    try { v.currentTime = Math.max(0, Math.min(v.duration || Infinity, t)); } catch (_) { /* not loaded yet: startAt has it */ }
    if (play) v.play().catch(() => stageWord(run, 'Press play to go on here.'));
    sendBeat(run);
    info(run);
}

async function castDo(run, action, extra = {}) {
    if (P !== run || !run.cast) return;
    try {
        const res = await post(API + 'cast/do', { session: G.ctx.session(), action, ...extra });
        const d = await res.json().catch(() => ({}));
        if (P !== run || !run.cast) return;
        if (!res.ok || !d.ok) tell(d.said || d.error || 'The board did not take that.', true);
        if (d.cast) Object.assign(run.cast, d.cast);
        castPaint(run);
    } catch (_) { if (P === run) tell('The board could not be reached.', true); }
}

function castPress(run, what) {
    const k = run.cast;
    if (!k) return;
    if (what === 'here') castStop(run, true);
    else if (what === 'toggle') castDo(run, k.paused || k.ended ? 'play' : 'pause');
    else if (what === 'back') castDo(run, 'seek', { to: '-30' });
    else if (what === 'fwd') castDo(run, 'seek', { to: '+30' });
}

async function castPoll(run) {
    if (P !== run || !run.cast || run.castPolling) return;
    run.castPolling = true;
    try {
        const c = await castState();
        if (P !== run || !run.cast || run.stopping || !c) return;    // no answer: the board is believed to be as it was
        if (G) G.boards = c.boards || [];
        if (!c.cast || c.cast.id !== run.id) {                       // taken off at the board or elsewhere, ended a while ago, or another film is on it now
            const k = run.cast;
            castLeft(run, k.t, false);
            if (!run.ended) tell('The film is no longer on the board. Press play to go on here.', true, 12000);
            return;
        }
        Object.assign(run.cast, c.cast);
        if (c.cast.error && c.cast.error !== run.castErr) tell(`The film stopped on the board: ${c.cast.error}`, true, 12000);   // said once, not at every look
        run.castErr = c.cast.error || '';
        castPaint(run);
        if (!run.cast.paused && !run.cast.ended && Date.now() - (run.castSaved || 0) > CHECKPOINT_S * 1000) {
            run.castSaved = Date.now();
            checkpoint(run);
        }
    } finally { run.castPolling = false; }
}

// ── her hand on the player ───────────────────────────────────────────────────
// What she asked of the player with her tool (watch.control on the server):
// play, pause, another place, the volume. It comes over the app's event bus at
// once, and again in the reply to the next beat in case that word was missed;
// each thing has a rising number and is done once. The beat sent right after
// says it was done (`did`), which is what her tool waits for. Only the board
// that holds the film does it. A word over the film says who moved it.

function doThese(list, chat, board) {
    if (G && Array.isArray(list) && chat != null && chat === G.ctx.session()) {
        const open = list.filter(c => c?.action === 'open').pop();
        if (open) { openAsked(open); return; }
        if (list.some(c => c?.action === 'shelf')) { shelfAsked(); return; }
    }
    const run = P;
    if (!run || !G || !Array.isArray(list) || run.cast) return;      // on a board: its own player does what she asks
    if (chat != null && chat !== G.ctx.session()) return;
    if (board && board !== BOARD) return;                            // another page has the film
    const v = run.video;
    let did = false;
    for (const c of list) {
        const n = Number(c?.n) || 0;
        if (!n || n <= (run.did || 0)) continue;                     // done already
        run.did = n; did = true;
        if (c.action === 'play') {
            v.play().catch(() => tell('She pressed play, and the browser wants a press of yours first.', true));
            tell('She pressed play.', false, 4000);
        } else if (c.action === 'pause') {
            v.pause();
            tell('She paused the film.', false, 4000);
        } else if (c.action === 'seek' && Number.isFinite(Number(c.t))) {
            v.currentTime = Math.max(0, Math.min(v.duration || Infinity, Number(c.t)));
            tell(`She moved the film to ${clock(Number(c.t))}.`, false, 4000);
        } else if (c.action === 'volume' && Number.isFinite(Number(c.level))) {
            const level = Math.max(0, Math.min(1, Number(c.level) / 100));
            const duck = Math.max(0, Math.min(100, Number(G.settings?.duck ?? 30))) / 100;
            run.base = level;
            if (level > 0) v.muted = false;
            v.volume = run.ducked ? level * duck : level;
            tell(`She set the volume to ${Math.round(level * 100)}.`, false, 4000);
        }
    }
    if (did) { clearTimeout(run.beatT); sendBeat(run); }
}

// She put a film on herself (her movie_library tool): the board plays it, as a click on its row would.
// The ask comes as a bus word to a board that is open, and on a beat's reply to one that just opened
// beside the chat for it. Each ask is taken once (its number).
async function openAsked(c) {
    const me = G, n = Number(c?.n) || 0;
    if (!G || !c?.id || n <= (G.opened || 0)) return;
    G.opened = n;
    // She may have put it on a board's glass (her tool's `on`): this page is then its remote, and must
    // not play it as well. What is on a board is asked first.
    const k = await castState();
    if (G !== me) return;
    if (k) { G.boards = k.boards || []; G.cast = k.cast || null; }
    const onBoard = !!(G.cast && G.cast.id === c.id);
    if (P && P.id === c.id && !!P.cast === onBoard) return;          // it is on already, where she put it
    if (P) {
        const run = P;
        if (run.cast && !onBoard) await castStop(run, false);        // as the shelf button: the other film leaves the board too
        if (G !== me) return;
        if (onBoard) run.cast = null;                                // (this page played it itself: its leaving must not take it off the board she just put it on)
        teardown();
    }
    if (!G.files.some(x => x.id === c.id)) await refresh();          // the library not read yet, or a file added since
    if (G !== me || P) return;
    G.picker = null;
    if (!G.files.some(x => x.id === c.id)) { shelf(); say('She asked for a film that is not on the shelf.', true); return; }
    play(c.id);
    if (P) tell('She put this on.', false, 5000);
}

// She put the film away (her tool's stop): back to the shelf, as the shelf button.
function shelfAsked() {
    if (!G || !P) return;
    P.cast = null;                                                   // (a film she took off its board is off it already)
    teardown();
    refresh().then(() => G && !P && shelf());
}

function beatSoon(run) {
    clearTimeout(run.beatT);
    run.beatT = setTimeout(() => sendBeat(run), 400);        // a scrub's pause-play-pause settles first
}

// Her turn ended. A turn that failed says so over the film (three in a row:
// with what usually cures it, once); two silent ones in a row are worth a
// word. The room's own pill counts the failures.
const STUCK = ' Her turns on this film keep failing. If the reason is that the chat is longer than the model can hold: lower Context Limit in Settings > LLM to what the model\'s server really loaded. She is asked again by herself, less and less often.';
function herTurnEnds(d) {
    if (!G || d?.chat !== G.ctx.session()) return;
    if (G.ctx.beside && d.source !== 'cadence') return;     // her main chat: only her own lines on the film are the film's
    if (d.error) {
        G.failed = (G.failed || 0) + 1;
        tell(`Her turn did not go through: ${d.error}` + (G.failed === 3 ? STUCK : ''), true, G.failed === 3 ? 30000 : 15000);
    }
    else if (d.source === 'cadence') {
        // one quiet turn is nothing; two in a row is worth a word (a model that
        // thinks until its reply room is gone says nothing, for minutes each time)
        if (d.text) G.quiet = 0;
        else if (d.why && ++G.quiet >= 2) tell(`Her last ${G.quiet} turns had no words: ${d.why}.`, true, 15000);
    }
    if (d.text && !d.error) G.failed = 0;                            // a turn went through: a later run of failures is said again
    if (d.text && !G.toolsChecked) { G.toolsChecked = true; checkTools(); }
}

// ── how much of a film she keeps in view ─────────────────────────────────────
// Tucked under the shelf, closed until someone opens it (Krem, 2026-12-29: a
// word that is there when wanted and not in sight otherwise). What this
// chat's last send measured (/context): what the model holds, what her
// prompt and tools take of it every turn, and about how much film that
// leaves. Her toolset is the person's to pick: this says what it costs.
const FILM_TOKENS_MIN = 150;     // what a minute of film adds to the chat (her line and its cue; the pictures are never kept)

function viewLines(r) {
    const m = r?.meter || {}, p = r?.parts || {};
    const k = (n) => n >= 10000 ? Math.round(n / 1000) + 'K' : (Math.round(n / 100) / 10) + 'K';
    if (!m.measured) return [['Not measured yet: this fills in after her first line in this room since Sapphire started.']];
    const windows = [m.limit, m.server].filter(n => Number(n) > 0);
    if (!windows.length) return [['Context Limit is off and this model\'s server does not say what it holds, so nothing is trimmed.']];
    const window = Math.min(...windows), fixed = (Number(p.system) || 0) + (Number(p.schemas) || 0);
    const how = m.learned ? 'its server refused a longer turn and said so; Sapphire fits to that and tries the full size again now and then'
        : Number(m.server) > 0 ? 'its server says so'
        : 'learned' in m ? 'that is Context Limit: this server does not say what it really holds. If the model was loaded with less, one turn is refused, Sapphire reads the real size from the refusal and carries on'
        : 'that is Context Limit: this server does not say what it really holds. If the model was loaded with less she goes silent mid-film, so set Context Limit (Settings > LLM) to what the server loaded';
    const out = [[`The model holds ${k(window)} tokens (${how}).`],
        [`Her prompt takes ${k(Number(p.system) || 0)} and her tools ${k(Number(p.schemas) || 0)} of that on every turn.`]];
    const room = window * 0.75 - fixed;                  // a quarter is kept for her reply
    const span = (min) => min >= 60 ? `${Math.floor(min / 60)} h ${String(Math.round(min % 60)).padStart(2, '0')}` : `${Math.max(0, Math.round(min))} min`;
    if (room <= 0) out.push(['That leaves no room for the film: she will say so instead of answering.', 'tip']);
    else if (room * 0.65 / FILM_TOKENS_MIN >= 240) out.push(['A whole film stays in her view.']);
    else out.push([`So about the last ${span(room * 0.65 / FILM_TOKENS_MIN)} to ${span(room / FILM_TOKENS_MIN)} of a film stays in her view; what came before is still in the chat, out of her sight.`]);
    if (Number(p.schemas) / window >= TOOLS_SHARE) out.push(['A smaller toolset for this chat (the room\'s sidebar) would keep more of the film in her view.', 'tip']);
    if (m.out_of_view) out.push([`Right now ${m.out_of_view} of the oldest turns are out of her view.`]);
    return out;
}

function viewHtml() {
    const esc = G.ctx.esc;
    return (G.view || [['…']]).map(([text, cls]) => `<p${cls ? ` class="${cls}"` : ''}>${esc(text)}</p>`).join('');
}

async function readView() {
    const me = G;
    try {
        const res = await post('/api/commands/run?chat=' + encodeURIComponent(me.ctx.session()), { line: '/context' });
        me.view = viewLines(await res.json());
    } catch (e) { me.view = [['Could not be read just now.']]; }
    const el = G === me && !P && me.el.querySelector('#mn-view');
    if (el) el.innerHTML = '<summary>How much of a film she keeps in view</summary>' + viewHtml();
}

// Once per board, after her first line: what her tools cost in this model's
// window, as that send measured it (/context). Heavy tools leave little room
// for the film, so the early scenes leave her view sooner. Her toolset is the
// person's to pick: this only says so.
async function checkTools() {
    try {
        const res = await post('/api/commands/run?chat=' + encodeURIComponent(G.ctx.session()), { line: '/context' });
        const r = await res.json();
        const m = r?.meter || {}, tools = Number(r?.parts?.schemas) || 0;
        const windows = [m.limit, m.server].filter(n => Number(n) > 0);
        const k0 = (n) => Math.round(n / 1000) + 'K';
        // The one way a long film ends her for the night: Sapphire trims the chat to the model's window, and
        // goes by Context Limit when the model's server does not say how much it really holds. A limit above
        // the real window is found out an hour in, and every turn after that is refused.
        // (A core that reads the real size from the server's refusal answers with `learned` in the meter:
        // there the refused turn is sent again smaller and nothing ends, so no warning.)
        if (!('learned' in m) && m.measured && Number(m.limit) > 0 && !(Number(m.server) > 0) && load(LS_WINDOW) !== String(m.limit)) {
            store(LS_WINDOW, String(m.limit));
            tell(`Sapphire could not read from this model's server how much it really holds, and is going by Context Limit (${k0(m.limit)}). If the model was loaded with less, she goes silent mid-film: set Context Limit (Settings > LLM) to what the server loaded.`, true, 30000);
            return;
        }
        if (!m.measured || !windows.length || !tools) return;
        const window = Math.min(...windows);
        if (tools / window < TOOLS_SHARE) return;
        const k = (n) => Math.round(n / 1000) + 'K';
        const words = `Her tools take about ${k(tools)} of the ${k(window)} tokens this model holds, so a long film's early scenes leave her view sooner. A smaller toolset for this chat (the room's sidebar) leaves more of the film in.`;
        console.info('[MOVIE]', words);
        if (G) { G.msg = words; G.bad = false; }
        tell(words, false, 20000);
    } catch (e) { /* no report, no word */ }
}

// ── her voice ────────────────────────────────────────────────────────────────
// Her unprompted lines are spoken by the room, behind the room's own 🔊 (off
// until someone turns it on, and in the sidebar: out of reach in fullscreen).
// This button is that one, on the stage.

function roomVoice() { return G?.ctx.root()?.querySelector('#gr-speak') || null; }
function voiceOff() {
    if (G?.ctx.beside) return !!G.ctx.voice && !G.ctx.voice();       // beside a chat: the page's own TTS switch
    const b = roomVoice();
    return !!b && !b.textContent.includes('🔊');
}

function paintVoice(run) {
    const b = run.stage.querySelector('#mn-voice');
    if (!b) return;
    const room = roomVoice();
    if (!room) { b.style.display = 'none'; return; }
    const off = voiceOff();
    b.textContent = off ? '🔇' : '🔊';
    b.title = off ? 'Her voice is off: her lines only show as words. Click to turn it on.' : 'Her voice is on. Click to turn it off.';
    b.classList.toggle('on', off);
    b.parentElement.classList.toggle('warn', off);
}

function duckTick(run) {
    if (P !== run) return;
    // the room's own word too: a seat with a voice of its own may be spoken through a player the app's audio does not count
    const speaking = run.talking || audio.isTtsPlaying() || audio.isLocalTtsPlaying() || !!G?.ctx.speaking?.();
    const level = Math.max(0, Math.min(100, Number(G?.settings?.duck ?? 30))) / 100;
    if (speaking && !run.ducked) { run.ducked = true; run.video.volume = Math.max(0, Math.min(1, run.base * level)); }
    else if (!speaking && run.ducked) { run.video.volume = run.base; run.ducked = false; }
}

// ── hold to talk ─────────────────────────────────────────────────────────────

async function startTalking(run) {
    const btn = document.getElementById('mic-btn');
    if (!btn || run.talking) return;
    if (!getSttEnabled()) { tell('Speech-to-text is off (Settings › STT), so there is nothing to listen with.', true); return; }
    if (!getSttReady()) { tell(btn.dataset.sttWhy || 'The speech model is still loading. Try again in a moment.', true); return; }
    run.talking = true;
    if (audio.isTtsPlaying() || audio.isLocalTtsPlaying()) audio.stop(true);     // you spoke over her: the mic should hear you, not her
    run.stage.querySelector('#mn-talking')?.classList.add('on');
    run.stage.querySelector('#mn-talk')?.classList.add('on');
    duckTick(run);
    sendBeat(run);                                                                // her own line does not start while you are mid-sentence
    run.pressP = audio.handlePress(btn).catch((e) => console.warn('[MOVIE] mic', e));
}

async function stopTalking(run, drop = false) {
    if (!run.talking) return;
    run.talking = false;
    run.sending = true;                           // until your words have gone: her own line does not start in between
    run.stage.querySelector('#mn-talking')?.classList.remove('on');
    run.stage.querySelector('#mn-talk')?.classList.remove('on');
    duckTick(run);
    const btn = document.getElementById('mic-btn');
    if (!btn) { run.sending = false; return; }
    try {
        // A tap shorter than the mic takes to open: wait for it to open, THEN close
        // it. Releasing first left it recording with nothing on screen to say so,
        // and the next press sent everything it had heard since.
        await run.pressP;
        const got = await audio.handleRelease(btn, async (text) => {
            if (drop || !text) return;
            await lineOut(run, text, false);          // in line behind anything typed that is still on its way
        });
        if (drop || P !== run) return;
        // undefined = the mic never opened; null = it did and no words came back
        if (got === undefined) tell("The microphone did not open. Check this page's mic permission (the icon left of the address).", true);
        else if (got === null) tell("Didn't catch any words. Hold T (or the 🎤) while you talk.", false, 5000);
    } catch (e) { console.warn('[MOVIE] mic', e); }
    finally { run.sending = false; }
}

// The server's frames of the last stretch, to go with spoken or typed words. The
// film's name, its place and its lines ride every turn by themselves. Over a
// film the person PAUSED, it is the one frame on the screen, whole: they are
// asking about what they are looking at (a talk button held over a running
// film is not that pause).
async function lookFrames(run) {
    if (!G) return [];
    try {
        const v = run?.video;
        const still = run && P === run && !run.cast && run.arrived && !run.ended && v?.paused ? placeOf(run) : null;
        const d = await send('POST', 'look', still === null ? { session: G.ctx.session() } : { session: G.ctx.session(), still });
        return (d.frames || []).map(f => ({ ...f, filename: 'movie.jpg' }));
    } catch (_) { return []; }
}

// A TYPED line goes to her with the picture too (Krem, 2026-12-29). Her own
// turns come with a sheet of frames, and so does a spoken line (the talk
// button). A typed one carried the dialogue only, and every line you type
// puts her own turn off by a fresh gap: in a whole-film test with a talkative
// person she had seen one sheet in the first 27 minutes. The composer's Send
// and Enter are taken here, ahead of core's own handlers, and the line goes
// the way a spoken one does. Left to core as they are: Stop, a slash command,
// a line with a file or picture attached, an empty box. The room's "send
// frames" switch still decides: off, the line goes without one.
//
// Lines go in the order they were typed, each after its own frames have come
// (or SHEET_WAIT_MS has passed: a NAS in a bad moment does not hold a line).
// A second Enter while the first line was fetching its frames used to go
// straight to core and overtake it. The box says "Sending" meanwhile: an
// empty box with no bubble yet reads as a line that was lost.
const SHEET_WAIT_MS = 6000;

function putBack(text, chat = null) {
    const input = document.getElementById('prompt-input');
    if (!input || !text) return;
    if (chat && (document.getElementById('chat-select')?.value || '') !== chat) {
        // beside a chat, and another chat is on screen now: in ITS box the next Enter would send a remark
        // about the film there
        showToast(`Not sent: "${text.length > 60 ? text.slice(0, 60) + '…' : text}" was for the film beside ${chat}.`, 'warning', 9000);
        return;
    }
    input.value = input.value.trim() ? text + '\n' + input.value : text;
    input.dispatchEvent(new Event('input', { bubbles: true }));
}

// A sheet of ours back in the composer: a line taken out of the queue (its
// x), or one whose send failed, is given back by core with what it carried.
// Left there, it would ride the person's NEXT line as an old picture, and
// make this board stand aside for it.
function dropOldSheets() {
    const staged = getPendingUploadImages();
    let gone = 0;
    for (let i = staged.length - 1; i >= 0; i--) if (staged[i]?.filename === 'movie.jpg') { removePendingUploadImage(i); gone++; }
    if (gone) updateImagePreviewArea();
}

// One line of the person's, typed or spoken, on its way to her: its frames
// first (SHEET_WAIT_MS at most), then the send, each line behind the one
// before it. Resolves when the line has been handed over, not when she has
// answered.
function lineOut(run, text, refocus, after = () => {}) {
    const chat = G?.ctx.beside ? G.ctx.session() : null;         // whose line it is, should the chat on screen change meanwhile
    run.typed = (run.typed || Promise.resolve()).then(async () => {
        const images = P === run ? await Promise.race([lookFrames(run), new Promise(r => setTimeout(() => r([]), SHEET_WAIT_MS))]) : [];
        after();
        if (P !== run || !G) { putBack(text, chat); return; }    // the film was closed meanwhile: the words are back in the box, not gone
        // not waited for: the room's send takes the box before its first wait, so the next line
        // keeps its place, and it does not sit here until her whole reply to this one has ended
        sendTalk(run, { text, images, refocus, chat }).catch(() => putBack(text, chat));
    }).catch(() => { after(); putBack(text, chat); });
    return run.typed;
}

function typedLines(run) {
    run.typed = run.typed || Promise.resolve();
    run.typing = 0;
    let was = null;
    const waiting = (input, on) => {
        if (on && was === null) { was = input.placeholder; input.placeholder = 'Sending your line...'; }
        else if (!on && was !== null) { input.placeholder = was; was = null; }
    };
    const take = (e) => {
        if (P !== run || !G) return;
        if (G.ctx.beside && (document.getElementById('chat-select')?.value || '') !== G.ctx.session()) return;   // another chat is on screen: its lines are its own
        if (run.rest) return;                            // the film is at rest: a line is the plain chat's, with no picture
        const input = document.getElementById('prompt-input');
        if (!input) return;
        if (e.type === 'keydown') {
            if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.target !== input) return;
        } else if (!e.target.closest?.('#send-btn')) return;
        const text = input.value.trim();
        if (!text || text.startsWith('/')) return;
        dropOldSheets();
        if (hasPendingUploadImages()) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        input.value = '';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        run.typing += 1;
        waiting(input, true);
        let told = false;
        lineOut(run, text, true, () => {
            if (told) return;
            told = true;
            run.typing = Math.max(0, run.typing - 1);
            if (!run.typing) waiting(input, false);
        });
    };
    document.addEventListener('click', take, true);
    document.addEventListener('keydown', take, true);
    run.typedOff = () => {
        document.removeEventListener('click', take, true); document.removeEventListener('keydown', take, true);
        const input = document.getElementById('prompt-input');
        if (input) waiting(input, false);
    };
}

// Your words to her. She is mid-line: they wait their turn in the chat's own
// inbox on the server, in order, as any typed line does (`queue`). The board
// used to keep ONE such line itself and send it "when her turn ends", an
// event that never comes after a reply to you: the words were dropped three
// minutes later with nothing said, and a second line wiped the first.
async function sendTalk(run, item) {
    const ctx = G?.ctx;
    if (!ctx) { putBack(item.text, item.chat); return; }
    // glance: the frames are what is on the screen as the person speaks, shown to her for this turn only (as
    // her own lines' frames are). Sent as pasted pictures they stayed in the chat and rode the next three turns.
    const sent = await ctx.sendTurn({ text: item.text, images: item.images, refocus: !!item.refocus, queue: true, glance: true });
    if (sent === false) putBack(item.text, item.chat);               // the room closed under it: back in the box
}
