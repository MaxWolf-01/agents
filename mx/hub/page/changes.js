// What was changed on a page of the drain's and the drain has not said back yet, which the page shows as if it had.
// Plain JavaScript that touches no document, since GNOME's top bar runs this file as it stands, beside the hub.
import { commands } from "./week.js";

/** @typedef {import("./week.js").Budget} Budget */
/** @typedef {import("./week.js").Change} Change */

/** Each press of an arrow shows at once; the drain hears where they end. @param {() => void} act */
const pause = (act) => {
  const timer = setTimeout(act, 700);
  return () => clearTimeout(timer);
};

/**
 * @param {object} of
 * @param {(args: string[]) => Promise<string | null>} of.send runs one command of `drain`; why it failed, null where it did not
 * @param {() => void} of.changed what is shown is another
 * @param {(why: string | null) => void} of.answered what became of what was sent last
 * @param {(act: () => void) => () => void} [of.later] runs `act` after a pause unless the returned function is called first
 */
export function changes({ send, changed, answered, later = pause }) {
  /** @type {Record<string, Change>} */
  const mine = {};
  /** What of `mine` the drain took, which its next word holds. @type {Record<string, Change>} */
  const landed = {};
  /** @type {Record<string, () => void>} */
  const nudging = {};
  /** @type {{ id: string, to: Change } | null} */
  let trial = null;
  let sending = Promise.resolve();

  /** @param {string} id @param {Budget} b @returns {Budget} */
  const shown = (id, b) => ({ ...b, ...mine[id], ...(trial?.id === id ? trial.to : {}) });
  /** One change lands before the next is sent, in the order they were made. @param {string[][]} all @param {string} [id] */
  const run = (all, id) => {
    const sent = id === undefined ? undefined : mine[id];
    sending = sending.then(async () => {
      for (const args of all) {
        const why = await send(args);
        if (why !== null && id !== undefined && mine[id] === sent) delete mine[id];
        if (why !== null) return answered(why);
      }
      if (id !== undefined && sent) landed[id] = sent;
      answered(null);
    });
    return sending;
  };
  /** @param {string} id @param {Change} what */
  const put = (id, what) => {
    mine[id] = { ...mine[id], ...what };
    changed();
  };
  /** @param {string} id @param {Budget} b as the drain says it @param {Change} what */
  const change = (id, b, what) => {
    const all = commands(id, shown(id, b), what);
    put(id, what);
    return run(all, id);
  };
  return {
    shown, run, change,
    /** @param {string} id @param {Budget} b as the drain says it @param {Change} what */
    nudge(id, b, what) {
      put(id, what);
      nudging[id]?.();
      nudging[id] = later(() => {
        delete nudging[id];
        run(commands(id, b, mine[id] ?? what), id);
      });
    },
    /** Shows a change that is not made yet, while its point is dragged. @param {string} id @param {Change} to */
    attempt(id, to) {
      trial = { id, to };
      changed();
    },
    /** Lets go of the point, where it stands or back where it was. @param {Budget} b as the drain says it @param {boolean} keeps */
    drop(b, keeps) {
      const was = trial;
      trial = null;
      if (was && keeps) return change(was.id, b, was.to);
      changed();
    },
    /** The drain said how its budgets stand. */
    heard() {
      for (const id in landed) {
        if (mine[id] === landed[id]) delete mine[id];
        delete landed[id];
      }
    },
  };
}
