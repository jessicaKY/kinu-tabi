const body = document.body;
const menu = document.querySelector('[data-menu]');
const openButton = document.querySelector('[data-menu-open]');
const closeButton = document.querySelector('[data-menu-close]');
const header = document.querySelector('[data-header]');
const languageButton = document.querySelector('[data-language]');

function setMenu(open) {
  menu.classList.toggle('is-open', open);
  menu.setAttribute('aria-hidden', String(!open));
  openButton.setAttribute('aria-expanded', String(open));
  body.classList.toggle('menu-open', open);
  if (open) closeButton.focus();
  else openButton.focus();
}

openButton.addEventListener('click', () => setMenu(true));
closeButton.addEventListener('click', () => setMenu(false));
document.querySelectorAll('[data-menu-link]').forEach((link) => link.addEventListener('click', () => setMenu(false)));
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && menu.classList.contains('is-open')) setMenu(false);
});

window.addEventListener('scroll', () => header.classList.toggle('is-scrolled', window.scrollY > 24), { passive: true });

let language = 'zh';
languageButton.addEventListener('click', () => {
  language = language === 'zh' ? 'en' : 'zh';
  document.documentElement.lang = language === 'zh' ? 'zh-Hant' : 'en';
  document.querySelectorAll('[data-zh][data-en]').forEach((element) => {
    element.textContent = element.dataset[language];
  });
  const labels = languageButton.querySelectorAll('span:not([aria-hidden])');
  labels.forEach((label) => label.classList.remove('is-active'));
  labels[language === 'zh' ? 0 : 1].classList.add('is-active');
});

document.querySelectorAll('.finder-step').forEach((step) => {
  step.querySelectorAll('[data-choice]').forEach((button) => {
    button.addEventListener('click', () => {
      step.querySelectorAll('[data-choice]').forEach((item) => item.classList.remove('is-selected'));
      button.classList.add('is-selected');
    });
  });
});
