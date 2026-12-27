// What may leave this machine for a voice, a transcription or a model that reads the talk. What names helferline,
// max's work, does not: it is told as something at work, and no more.

const WORK = String.raw`helfer[\W_]*line`;

/** Whether `text`, or a text anywhere in it, names his work. */
export const namesWork = (value: unknown): boolean => (typeof value === "string" ? new RegExp(WORK, "i").test(value) : typeof value === "object" && value !== null && Object.values(value).some(namesWork));

/** `text`, with `instead` in place of each line that names his work, or of the lines that do together. */
export const outwardLines = (text: string, instead: string) => text.replace(new RegExp(`^.*${WORK}.*$`, "gim"), () => instead);
