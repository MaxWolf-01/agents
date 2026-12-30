// The reading state: which files are viewed and what context is open. That is one reader's progress and not the review's, so it stays in the
// browser, shared by its tabs on the page, and out of the file a shared page carries.
import type { Opened, StateFile } from "./data.ts";
import { parsed } from "./saving.ts";

export interface Marks {
  viewed: Set<string>;
  /** By file key. */
  expand: Map<string, Opened>;
}
type Kept = Pick<StateFile, "viewed" | "expand">;
export const reading = (store: Pick<Storage, "getItem" | "setItem">, key: string) => {
  const kept = () => { const r = parsed<Kept>(store, key); return r && typeof r === "object" ? r : null; };
  const marks = (r: Kept): Marks => ({ viewed: new Set(r.viewed ?? []), expand: new Map(r.expand ?? []) });
  const keep = (m: Marks) => { try { store.setItem(key, JSON.stringify({ viewed: [...m.viewed], expand: [...m.expand] })); } catch (e) {} };
  return {
    /** The marks kept here; before there are any, those of a state file written when they were the file's, kept here from then on. */
    load(file: StateFile): Marks {
      const here = kept();
      if (here) return marks(here);
      const taken = marks(file);
      if (taken.viewed.size || taken.expand.size) keep(taken);
      return taken;
    },
    /** Read, changed and written, so two tabs that change different marks never erase each other's. The viewed marks come back whole, another tab's
     * included; the opened context stays the tab's own, since only its hunks are open the way it recorded. */
    change(mine: Marks, change: (m: Marks) => void): Set<string> {
      const here = kept(), m = marks({ viewed: here?.viewed ?? [...mine.viewed], expand: here?.expand ?? [...mine.expand] });
      change(m);
      keep(m);
      return m.viewed;
    },
    /** The viewed marks as another tab left them; null where they are the ones this tab has. */
    changedElsewhere(viewed: ReadonlySet<string>): Set<string> | null {
      const here = kept(), now = new Set(here?.viewed ?? []);
      return !here || (now.size === viewed.size && [...now].every((k) => viewed.has(k))) ? null : now;
    },
  };
};
