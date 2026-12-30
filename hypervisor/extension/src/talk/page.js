// The page's end of a talk: the microphone, the sound, and what he sees. What to do is this machine's process's to say.

const $ = (id) => document.getElementById(id);
let socket, context, microphone, mic, sent, peer, playing, out, awake;
let on = false;
let broken = "";
let view = { line: "closed", lines: [], left: 0, quietUntil: 0, answers: [], usd: 0 };

$("start").onclick = begin;
$("end").onclick = () => tell({ type: "stop" });
$("try").onclick = () => (trying ? hush() : sample());

/** Starts a talk: only once the page can be heard is the microphone opened, and the talk's process told. */
async function begin() {
	if (on) return;
	on = true;
	clearInterval(asking);
	delete document.body.dataset.silent;
	hush();
	say("");
	try {
		context = new AudioContext({ latencyHint: "interactive" });
		context.onstatechange = again;
		out = loud(context, $("voice"));
		const silent = await silence();
		if (silent) return refused(silent);
		microphone = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
		await context.audioWorklet.addModule("/mic.js");
		mic = new AudioWorkletNode(context, "mic", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
		sent = context.createMediaStreamDestination();
		context.createMediaStreamSource(microphone).connect(mic).connect(sent);
		mic.port.onmessage = ({ data }) => {
			if (data.stirred) tell({ type: "stirred" });
			else if (data.level !== undefined) $("dot").style.setProperty("--level", Math.max(0, Math.min(1, (data.level + 60) / 45)));
		};
		connect();
	} catch (error) {
		stop();
		say(error.name === "NotAllowedError" ? "The browser does not let this page hear you: allow the microphone, then start." : `${error.message}: press start.`);
	}
}

/** Has the voice's sound come out, and says why it does not where it does not. */
function silence() {
	const late = new Promise((done) => setTimeout(done, 3000, "This computer plays no sound: look at its output."));
	return Promise.race([Promise.all([$("voice").play(), context.resume()]).then(() => "", ({ name, message }) => (name === "NotAllowedError" ? "The browser keeps this page silent until you do." : `The browser plays no sound: ${message}.`)), late]);
}

let asking;
/** No talk goes on that he cannot hear. All that is left of the page is the button, whose click lets the sound out and starts one. */
function refused(why) {
	stop();
	document.body.dataset.silent = "";
	$("why").textContent = why;
	document.title = "Click to start the talk";
	// He may allow the sound beside the address too, of which no event tells: https://developer.mozilla.org/en-US/docs/Web/API/Navigator/getAutoplayPolicy
	const allowed = () => navigator.getAutoplayPolicy("mediaelement") === "allowed";
	if (navigator.getAutoplayPolicy && !allowed()) asking = setInterval(() => allowed() && begin(), 500);
}

$("voice").onpause = again;
/** Where the sound stops in the middle of a talk, it is started again, or the talk ends. */
async function again() {
	if (document.body.dataset.on === undefined || (context.state === "running" && !$("voice").paused)) return;
	const silent = await silence();
	if (silent && on) refused(silent);
}

function connect() {
	socket = new WebSocket(location.origin.replace(/^http/, "ws"));
	socket.binaryType = "arraybuffer";
	socket.onopen = () => {
		tell({ type: "ready" });
		chime(660, 880);
		document.body.dataset.on = "";
		draw({ ...view, answers: [], lines: [] });
		// He watches the game, not this screen, and a computer left alone turns its microphone off with itself.
		navigator.wakeLock?.request("screen").then((lock) => (on ? (awake = lock) : lock.release())).catch(() => {});
	};
	socket.onclose = () => {
		if (!on) return;
		stop();
		say("The talk's process is gone; start it again with hv talk.");
	};
	socket.onmessage = ({ data }) => {
		if (typeof data !== "string") return playing?.play(data);
		const message = JSON.parse(data);
		({ offer, accept, stream, hush: () => playing?.hush(), hangup, state: ({ view }) => draw(view), show, over, unheard })[message.type]?.(message);
	};
}
const tell = (message) => socket?.readyState === WebSocket.OPEN && socket.send(JSON.stringify(message));

/** Closes the microphone and all sound. */
function stop() {
	on = false;
	hangup();
	for (const track of microphone?.getTracks() ?? []) track.stop();
	chime(880, 440);
	const closing = context;
	setTimeout(() => closing?.close(), 600);
	context = microphone = mic = undefined;
	awake?.release();
	awake = undefined;
	delete document.body.dataset.on;
	draw({ ...view, line: "closed" });
	const last = socket;
	socket = undefined;
	last?.close();
}

/** He said so aloud. A click on the button lets a sound out that the browser had kept back. */
function unheard() {
	refused("You said that you hear nothing. Turn up this computer's sound, or choose where it comes out, then click.");
}

function over({ view }) {
	draw(view);
	stop();
	void remember();
}

/** Two notes: up as the microphone opens, down as it closes. */
function chime(...notes) {
	if (context?.state !== "running") return;
	notes.forEach((note, i) => {
		const tone = new OscillatorNode(context, { frequency: note });
		const loud = new GainNode(context, { gain: 0 });
		const at = context.currentTime + 0.02 + i * 0.13;
		loud.gain.setValueAtTime(0, at);
		loud.gain.linearRampToValueAtTime(0.12, at + 0.02);
		loud.gain.exponentialRampToValueAtTime(0.0005, at + 0.24);
		tone.connect(loud).connect(context.destination);
		tone.start(at);
		tone.stop(at + 0.26);
	});
}

// WebRTC: the voice's service is at the other end.
async function offer() {
	letGo();
	const mine = (peer = new RTCPeerConnection());
	mine.createDataChannel("oai-events");
	mine.addTrack(sent.stream.getAudioTracks()[0], sent.stream);
	mine.ontrack = ({ streams, track }) => {
		const stream = streams[0] ?? new MediaStream([track]);
		// Chromium lets a stream from afar into the audio graph only while an element plays it too: https://crbug.com/933677
		far.srcObject = stream;
		context.createMediaStreamSource(stream).connect(out);
	};
	mine.onconnectionstatechange = () => mine.connectionState === "connected" && mic?.port.postMessage({ open: true });
	await mine.setLocalDescription(await mine.createOffer());
	if (mine.iceGatheringState !== "complete")
		await new Promise((done) => {
			mine.onicegatheringstatechange = () => mine.iceGatheringState === "complete" && done();
			setTimeout(done, 1500);
		});
	tell({ type: "offered", sdp: mine.localDescription.sdp });
}
const accept = ({ sdp }) => peer?.setRemoteDescription({ type: "answer", sdp });

function hangup() {
	letGo();
	mic?.port.postMessage({ open: false });
}
function letGo() {
	peer?.close();
	peer = undefined;
	playing?.stop();
	playing = undefined;
	far.srcObject = null;
}
const far = Object.assign(new Audio(), { muted: true, autoplay: true });

// PCM: this machine's process is at the other end, and speaks to the service.
function stream({ hears, speaks }) {
	letGo();
	// Firefox joins no two contexts of different rates, so the sound is brought to the service's here.
	const low = [0, 1].map(() => new BiquadFilterNode(context, { type: "lowpass", frequency: hears * 0.42 }));
	const take = new AudioWorkletNode(context, "take", { numberOfOutputs: 0, processorOptions: { rate: hears } });
	take.port.onmessage = ({ data }) => socket?.readyState === WebSocket.OPEN && socket.send(data);
	mic.connect(low[0]).connect(low[1]).connect(take);
	mic.port.postMessage({ open: true });
	let at = 0;
	let queued = [];
	playing = {
		play(data) {
			const pcm = new Int16Array(data);
			const buffer = context.createBuffer(1, pcm.length, speaks);
			buffer.getChannelData(0).set(Float32Array.from(pcm, (x) => x / 32768));
			const source = new AudioBufferSourceNode(context, { buffer });
			source.connect(out);
			at = Math.max(at, context.currentTime + 0.04);
			source.start(at);
			at += buffer.duration;
			queued.push(source);
			source.onended = () => (queued = queued.filter((one) => one !== source));
		},
		hush() {
			for (const source of queued) source.stop();
			queued = [];
			at = 0;
		},
		stop() {
			this.hush();
			take.port.onmessage = null;
			mic?.disconnect(low[0]);
		},
	};
}

function show({ href, text }) {
	$("shown").hidden = false;
	$("frame").src = href;
	$("link").href = href;
	$("link").querySelector("span").textContent = text;
}

/** Says what is broken on this page; what is broken behind it, the view says. */
function say(text) {
	broken = text;
	alarm();
}
/** Shows what is broken, with two low notes for it, since he does not look. */
function alarm() {
	const text = view.trouble ?? broken;
	if (text && text !== $("trouble").textContent) chime(220, 220);
	$("trouble").textContent = text;
}

/** What plays through `element`, every voice brought to one loudness: GPT-Live speaks some 8 dB more softly than Gemini. */
function loud(context, element) {
	const level = new DynamicsCompressorNode(context, { threshold: -34, knee: 12, ratio: 6, attack: 0.004, release: 0.2 });
	// Through an audio element, as the browser's echo cancelling wants it.
	const to = context.createMediaStreamDestination();
	level.connect(new GainNode(context, { gain: 1.7 })).connect(to);
	element.srcObject = to.stream;
	return level;
}

let trying;
/** Plays a sentence over and over, as loud as the voice will be. */
async function sample() {
	const mine = (trying = new AudioContext());
	$("try").querySelector("span").textContent = "stop";
	const buffer = await mine.decodeAudioData(await (await fetch("/sample.ogg")).arrayBuffer());
	if (trying !== mine) return;
	const source = new AudioBufferSourceNode(mine, { buffer, loop: true });
	source.connect(loud(mine, $("voice")));
	source.start();
	$("voice").play().catch(({ message }) => say(`The browser plays no sound: ${message}`));
}
function hush() {
	trying?.close();
	trying = undefined;
	$("try").querySelector("span").textContent = "try the loudness";
}

const ICONS = {
	held: "M12 6v6l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z",
	asks: "M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z",
	sending: "M12 6v6l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z",
	sent: "M20 6 9 17l-5-5",
	back: "M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3",
	placing: "M12 6v6l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z",
	whom: "M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z",
	unsent: "M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z",
};
const FATES = { placing: "whom it is for is being looked at", whom: "say whom it is for", asks: "waits for your yes", back: "taken back", unsent: "did not arrive" };

const make = (tag, props, ...inside) => {
	const node = Object.assign(document.createElement(tag), props);
	node.append(...inside);
	return node;
};

function draw(now) {
	view = now;
	alarm();
	document.body.dataset.line = view.line;
	const quiet = view.quietUntil > Date.now() && !view.current ? ` It is quiet until ${new Date(view.quietUntil).toTimeString().slice(0, 5)}.` : "";
	$("state").textContent = !on ? "The microphone is closed" : view.line === "closed" ? `Speak, and the voice wakes.${quiet}` : view.line === "opening" ? "The voice is waking" : "The voice hears you";
	$("device").textContent = on ? (microphone?.getAudioTracks()[0].label ?? "") : "A talk begins with what waits on you.";
	document.title = on ? "● Talk" : "Talk";
	$("now").hidden = !on || !view.current;
	$("current").textContent = view.current?.title ?? "";
	$("left").textContent = view.left > 1 ? `and ${view.left - 1} more` : "";
	if (view.current && !view.current.page) $("shown").hidden = true;
	$("lines").replaceChildren(...view.lines.map(({ who, text }) => make("p", { className: `v-small ${who}`, textContent: text })));
	$("lines").scrollTop = $("lines").scrollHeight;
	$("answers").replaceChildren(
		...view.answers.toReversed().map(({ item, words, fate, why }) => {
			const icon = make("span", { innerHTML: `<svg viewBox="0 0 24 24"><path d="${ICONS[fate]}"/></svg>` });
			return make("li", { className: fate }, icon, make("div", {}, make("div", { textContent: `"${words}"` }), make("p", { className: "v-small", textContent: item }), ...(FATES[fate] ? [make("p", { className: "v-small fate", textContent: why ? `${FATES[fate]}: ${why}` : FATES[fate] })] : [])));
		}),
	);
}

/** Shows the last talks, and where they are kept. */
async function remember() {
	const { dir, talks } = await fetch("/talks.json").then((got) => got.json()).catch(() => ({ talks: [] }));
	if (!dir) return;
	const time = (iso) => new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
	$("past").hidden = false;
	$("past").lastElementChild.replaceChildren(
		make("p", { className: "v-small", textContent: talks.length ? `Each is kept, word for word, in ${dir}` : `Each will be kept, word for word, in ${dir}` }),
		...talks.map(({ from, to, lines }) => {
			const minutes = Math.max(1, Math.round((new Date(to) - new Date(from)) / 60000));
			const said = make("div", { className: "said" }, ...lines.map(({ who, text }) => make("p", { className: `v-small ${who}`, textContent: text })));
			return make("details", {}, make("summary", { className: "v-small", textContent: `${time(from)}, ${minutes} min` }), said);
		}),
	);
}

const root = document.documentElement;
root.dataset.theme = { day: "day", night: "night" }[new URLSearchParams(location.search).get("theme")] ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "night" : "day");
$("scheme").onclick = () => (root.dataset.theme = root.dataset.theme === "night" ? "day" : "night");
pageKeys([
	{ key: "s", does: "start a talk", at: "#start" },
	{ key: "l", does: "try the loudness, or stop that", at: "#try" },
	{ key: "e", does: "end the talk", at: "#end" },
	{ key: "o", does: "open the page beside in a tab of its own", at: "#link" },
	{ key: "i", does: "day or night", at: "#scheme" },
]);

draw(view);
void remember();
if (!new URLSearchParams(location.search).has("try")) begin();
