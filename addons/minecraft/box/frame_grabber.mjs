// Keeps the bot's latest view (the MindServer's ~2 frames a second) in /srv/show/frames/latest.jpg, for the Nova
// gaming add-on's dry runs (2026-12-29). Run from Mindcraft's folder: node frame_grabber.mjs [--agent Nova]
import { io } from 'socket.io-client';
import { writeFileSync, renameSync } from 'fs';
const agent = process.argv.includes('--agent') ? process.argv[process.argv.indexOf('--agent') + 1] : 'Nova';
const dir = '/srv/show/frames';
let n = 0, last = 0;
function connect() {
  const socket = io('http://127.0.0.1:8080', { reconnection: true, reconnectionDelay: 2000 });
  socket.on('connect', () => { console.log('connected; listening for', agent); socket.emit('listen-to-agents'); });
  socket.on('bot-view', (name, view) => {
    if (name !== agent) return;
    if (view?.frame) {
      writeFileSync(`${dir}/.latest.jpg`, Buffer.from(view.frame));
      renameSync(`${dir}/.latest.jpg`, `${dir}/latest.jpg`);
      n++;
      if (Date.now() - last > 60000) { console.log(new Date().toISOString(), 'frames so far:', n); last = Date.now(); }
    } else if (view?.status) {
      if (Date.now() - last > 30000) { console.log('no frame:', view.status); last = Date.now(); }
    }
  });
}
connect();
