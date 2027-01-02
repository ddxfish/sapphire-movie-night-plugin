// Movie Night beside a chat (App View, 2026-12-31). The same board as in the
// Game Room (movie-night.js), mounted in the column beside a PLAIN chat: her
// main chat, with her whole day in it. There is no session here: nothing of
// this game is written into the chat's settings, and no "sit down" rows.
// The server keeps the film with the chat from the board's own beats
// (watch.py: the activity, her clock), and what is said while a film is on
// is marked as the film's, for her to fold into one note when it is over.
import { beside } from '/plugin-web/game-room/app/beside.js';

const API = '/api/plugin/game-movie-night/';
const NOT_HERE = "Movie Night opens beside a plain chat: not a private chat, a chat room or a game's own session.";

// movie-night.js keeps ONE board (its mount puts away the one before it). The latest open(), of this
// column or of one rendered after it, owns that board: an older one that is only now done mounting
// closes its own room and touches nothing else. (It used to overwrite the newer one's close(): a room
// was left listening for good, and her lines were spoken twice.)
let seq = 0;

export async function render(el, ctx) {
    let alive = true, close = null;
    const open = async () => {
        if (close) { try { close(); } catch (_) { /* already gone */ } close = null; }     // (before the count moves: it is still the board's owner)
        const mine = ++seq;
        el.replaceChildren();
        const chat = ctx.chat;
        if (!chat.name || chat.private) return;
        let st = null;
        try {
            const r = await fetch(API + 'state?session=' + encodeURIComponent(chat.name));
            st = r.ok ? await r.json() : null;
        } catch (_) { st = null; }
        if (!alive || mine !== seq) return;
        if (!st) { el.innerHTML = `<div class="view-placeholder">${NOT_HERE}</div>`; return; }
        const v = document.querySelector('meta[name="boot-version"]')?.content || '';
        const { game } = await import(`./movie-night.js?v=${v}&beside=1`);
        if (!alive || mine !== seq) return;
        const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
        const room = beside(el, {
            session: chat.name, state: st,
            game: 'movie-night',                     // the cadence strip at the top of the column: her pace, set here
            // where you are in which film: this plugin's own door (the room's verb needs a session)
            checkpoint: (args, leaving) => fetch(API + 'at', {
                method: 'POST', keepalive: !!leaving, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
                body: JSON.stringify({ session: chat.name, args }),
            }).catch(() => {}),
            film: (what) => ctx.activity?.(what),
        });
        const shut = () => {
            const ours = mine === seq;               // else a later open() has the board, and put ours away itself
            try { if (ours) game.unmount(); } catch (_) { /* already gone */ }
            room.close();
            if (ours) { try { ctx.activity?.(null); } catch (_) { /* gone */ } }
        };
        try { await game.mount(room.stage, room.ctx); } catch (e) { shut(); throw e; }
        if (!alive || mine !== seq) { shut(); return; }      // closed, or another chat, while it mounted
        close = shut;
    };
    const off = ctx.onChange(() => open());      // another chat beside it: the board opens again for that one
    await open();
    return () => { alive = false; off(); if (close) { try { close(); } catch (_) { /* already gone */ } close = null; } };
}
