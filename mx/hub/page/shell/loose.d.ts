// What main.ts reads of the document goes unchecked; the names it uses, and what it hands the modules and gets back, are checked.
interface Element { [read: string]: any }
interface EventTarget { [read: string]: any }
interface Event { [read: string]: any }
interface Window { [read: string]: any }

/** Of the house style's schemes.js, which the page loads beside this script. */
declare function flipScheme(): void;
