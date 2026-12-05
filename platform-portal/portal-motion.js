'use strict';

const motion = matchMedia('(prefers-reduced-motion: no-preference)');
const cards = [...document.querySelectorAll('[data-reveal]')];
const reveal = new IntersectionObserver((entries, observer) => {
  const entering = entries.filter(entry => entry.isIntersecting);
  for (const [index, {target}] of entering.entries()) {
    observer.unobserve(target);
    if (!motion.matches) continue;
    target.animate([
      {opacity: .15, translate: '0 34px', scale: '.975'},
      {opacity: 1, translate: '0 0', scale: '1'},
    ], {duration: 710, delay: Math.min(index, 3) * 75, easing: 'cubic-bezier(.22,.82,.23,1)', fill: 'backwards'});
  }
}, {threshold: .22});

cards.forEach(card => reveal.observe(card));
