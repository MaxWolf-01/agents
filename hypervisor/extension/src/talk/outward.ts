// What may leave this machine for a voice, a transcription or a model that reads the talk. What names helferline,
// max's work, does not: it is told as something at work, and no more.

const WORK = /helfer[\W_]*line/i;
const WORK_LINES = new RegExp(`^.*${WORK.source}.*$`, "gim");

/** Whether `text`, or a text anywhere in it, names his work. */
export const namesWork = (value: unknown): boolean => (typeof value === "string" ? WORK.test(value) : typeof value === "object" && value !== null && Object.values(value).some(namesWork));

/** `text`, with `instead` in place of each line that names his work, or of the lines that do together. */
export const outwardLines = (text: string, instead: string) => text.replace(WORK_LINES, () => instead);
