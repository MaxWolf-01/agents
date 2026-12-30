// What main.ts reads of the document goes unchecked; the names it uses, and what it hands the modules and gets back, are checked.
interface Element { [read: string]: any }
interface EventTarget { [read: string]: any }
interface Event { [read: string]: any }
interface Window { [read: string]: any }

/** The data diffview wrote into the page, in the script before this one. */
declare const DATA: import("../data.ts").Data;
/** highlight.js, in a script of its own before this one; none where the render could not fetch it. */
declare const hljs: any;
/** Of the house style's keys.js and schemes.js, which the page loads before this script. */
declare function pageKeys(keys: object[], title: string, detail: object): void;
declare const schemeKeys: object[];
