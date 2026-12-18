/* Video previews on media-first cards (nexpatch/look.html poster, infra plan
 * 051, D365). The poster macro loads this module once a card has a video;
 * a module runs once per page, however many cards load it.
 *
 *   <article class="np-media" data-np-preview>   while the card is hovered
 *     <video muted loop playsinline preload="none">  or has the focus, its
 *                                                     video plays without sound
 *                                                     over the picture; it
 *                                                     stops and rewinds after
 *
 * Never on its own and never when the person asks for reduced motion
 * (UX rule L6): then the picture stays. No framework, no dependency.
 */
const still = window.matchMedia("(prefers-reduced-motion: reduce)");

function start(card) {
  const video = card.querySelector("video");
  if (!video || still.matches) return;
  video.muted = true;
  const playing = video.play();
  if (playing && playing.then) {
    playing.then(() => card.classList.add("np-playing")).catch(() => {});
  } else {
    card.classList.add("np-playing");
  }
}

function stop(card) {
  const video = card.querySelector("video");
  card.classList.remove("np-playing");
  if (video) {
    video.pause();
    video.currentTime = 0;
  }
}

document.querySelectorAll(".np-media[data-np-preview]").forEach((card) => {
  card.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") start(card); });
  card.addEventListener("pointerleave", () => stop(card));
  card.addEventListener("focusin", () => start(card));
  card.addEventListener("focusout", (e) => { if (!card.contains(e.relatedTarget)) stop(card); });
});
still.addEventListener("change", () => {
  if (still.matches) document.querySelectorAll(".np-media.np-playing").forEach(stop);
});
