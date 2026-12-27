// What may leave this machine for a voice, a transcription or a model that reads the talk. What names helferline,
// max's work, does not: it is told as something at work, and no more.

const WORK = /helfer[\W_]*line/i;

/** Whether anything in `value` names his work. */
export const namesWork = (value: unknown): boolean => WORK.test(JSON.stringify(value) ?? "");

/** `text`, with `instead` in place of each line that names his work. */
export const outwardLines = (text: string, instead: string) => text.split("\n").map((line) => (namesWork(line) ? instead : line)).join("\n");
