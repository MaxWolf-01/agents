// The voices a talk can have, each with the keys it needs, as they are named in the environment.

import { cascade } from "./cascade.ts";
import { gemini } from "./gemini.ts";
import { gptLive } from "./gpt-live.ts";
import type { Voice } from "./voice.ts";

type Keys = Record<string, string>;
export const VOICES: Record<string, { keys: string[]; hears: string; voice(keys: Keys): Voice }> = {
	"gpt-live": { keys: ["OPENAI_API_KEY"], hears: "OpenAI", voice: (keys) => gptLive({ key: keys.OPENAI_API_KEY! }) },
	cascade: { keys: ["OPENAI_API_KEY", "ELEVENLABS_API_KEY"], hears: "ElevenLabs and OpenAI", voice: (keys) => cascade({ elevenlabs: keys.ELEVENLABS_API_KEY!, openai: keys.OPENAI_API_KEY! }) },
	gemini: { keys: ["OPENAI_API_KEY", "GEMINI_API_KEY"], hears: "Google and OpenAI", voice: (keys) => gemini({ key: keys.GEMINI_API_KEY! }) },
};
