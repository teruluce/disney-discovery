  for (const type of ['contextmenu', 'dragstart']) {
    document.addEventListener(type, event => {
      if (event.target instanceof HTMLImageElement) event.preventDefault();
    });
  }
