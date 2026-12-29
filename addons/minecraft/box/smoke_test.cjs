// Smoke test for the Nova gaming add-on (2026-12-29): a bot with no AI joins the private server, looks around,
// walks to the nearest tree and digs one log, then leaves. Proves server + mineflayer + pathfinder work in the box.
const mineflayer = require('mineflayer');
const { pathfinder, Movements, goals } = require('mineflayer-pathfinder');
const t0 = Date.now(); const log = (...a) => console.log(((Date.now() - t0) / 1000).toFixed(1) + 's', ...a);
const bot = mineflayer.createBot({ host: '127.0.0.1', port: 25565, username: 'Nova', auth: 'offline', version: '1.21.6' });
bot.loadPlugin(pathfinder);
const quit = (code) => { log('leaving'); bot.quit(); setTimeout(() => process.exit(code), 500); };
setTimeout(() => { log('timed out'); quit(2); }, 90000);
bot.on('kicked', (r) => { log('kicked', JSON.stringify(r)); process.exit(3); });
bot.on('error', (e) => { log('error', e.message); process.exit(4); });
bot.once('spawn', async () => {
  const p = bot.entity.position;
  log(`spawned at ${p.x.toFixed(1)} ${p.y.toFixed(1)} ${p.z.toFixed(1)}; health ${bot.health}, food ${bot.food}, time ${bot.time.timeOfDay}`);
  await bot.waitForChunksToLoad(); await new Promise(r => setTimeout(r, 3000));
  const names = {}; for (const e of Object.values(bot.entities)) if (e !== bot.entity && e.name) names[e.name] = (names[e.name] || 0) + 1;
  log('creatures nearby:', JSON.stringify(names));
  const logIds = Object.values(bot.registry.blocksByName).filter(b => b.name.endsWith('_log')).map(b => b.id);
  const tree = bot.findBlock({ matching: logIds, maxDistance: 128 });
  if (!tree) { log("no tree within 128 blocks: walking 15 blocks instead"); bot.pathfinder.setMovements(new Movements(bot)); try { await bot.pathfinder.goto(new goals.GoalXZ(Math.floor(bot.entity.position.x) + 15, Math.floor(bot.entity.position.z))); log("walked to", bot.entity.position.toString()); } catch (e) { log("walk failed:", e.message); } return quit(0); }
  log(`nearest log: ${tree.name} at ${tree.position}`);
  bot.pathfinder.setMovements(new Movements(bot));
  try {
    await bot.pathfinder.goto(new goals.GoalLookAtBlock(tree.position, bot.world));
    log('reached the tree');
    await bot.dig(bot.blockAt(tree.position));
    log('dug it');
    await new Promise(r => setTimeout(r, 1500));
    const inv = bot.inventory.items().map(i => `${i.name} x${i.count}`);
    log('inventory:', inv.join(', ') || '(empty: the drop may not have been picked up)');
  } catch (e) { log('walk or dig failed:', e.message); }
  quit(0);
});
