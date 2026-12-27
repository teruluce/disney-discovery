"""Update derived metadata without changing article text. Use --check in CI."""
import argparse
import base64
import hashlib
import html
import json
import re
from urllib.parse import urlencode
from site_support import BASE, ROOT, documents, canonical_path, is_redirect, is_retired

START = '<!-- BEGIN GENERATED METADATA -->'
END = '<!-- END GENERATED METADATA -->'
BLOCK = re.compile(r'\n?' + re.escape(START) + r'[\s\S]*?' + re.escape(END) + r'\n?')

SHARE_START = '<!-- BEGIN GENERATED SHARE -->'
SHARE_END = '<!-- END GENERATED SHARE -->'
SHARE_BLOCK = re.compile(re.escape(SHARE_START) + r'[\s\S]*?' + re.escape(SHARE_END) + r'\n')


def share_block(title, url, lang):
    # A plain link, as on BGS Chronicles: no script or external library.
    if lang == 'en':
        tags, group, aria, label = '#Disney #DisneyDiscovery', 'Share this article', 'Share this article on X (opens in a new tab)', 'Share on X'
    else:
        tags, group, aria, label = '#ディズニー #DisneyDiscovery', 'この記事を共有', 'この記事をXで共有する（新しいタブで開きます）', 'この記事をXで共有'
    href = 'https://x.com/intent/tweet?' + urlencode({'text': title + '\n\n' + tags, 'url': url})
    return (SHARE_START + '\n<div class="share" role="group" aria-label="' + group + '">'
            '<a class="share-link" href="' + html.escape(href, quote=True) + '" target="_blank" rel="noopener noreferrer" aria-label="' + aria + '">'
            '<span class="share-mark" aria-hidden="true">𝕏</span><span>' + label + '</span></a></div>\n' + SHARE_END + '\n')


def sync(check=False):
    docs = documents()
    pairs = {p: {} for p in docs}
    for path, doc in docs.items():
        for link in doc.all('link'):
            if link.attrs.get('rel') == 'alternate' and link.attrs.get('hreflang') in ('ja', 'en'):
                target = canonical_path(link.attrs.get('href', ''))
                if target in docs and target != path:
                    pairs[path][link.attrs['hreflang']] = target
                    lang = doc.all('html')[0].attrs['lang']
                    pairs[target][lang] = path
    pairs['articles/index.html']['en'] = 'en/articles/index.html'
    pairs['en/articles/index.html']['ja'] = 'articles/index.html'
    changed = []
    for path, doc in docs.items():
        if is_redirect(doc):
            continue
        source = (ROOT / path).read_text()
        clean = SHARE_BLOCK.sub('', BLOCK.sub('', source))
        doc_without_generated = type(doc)(clean)
        lang = doc.all('html')[0].attrs['lang']
        title = doc.all('title')[0].text
        description = doc.meta('description')
        url = doc.link('canonical')
        article = (path.startswith('articles/') or path.startswith('en/articles/') or path.startswith('journal/')) and not path.endswith('index.html') and not is_retired(doc)
        lines = []
        for key, target in sorted(pairs[path].items()):
            target_url = docs[target].link('canonical')
            if not any(n.attrs.get('hreflang') == key and n.attrs.get('href') == target_url for n in doc_without_generated.all('link')):
                lines.append('<link rel="alternate" hreflang="' + key + '" href="' + target_url + '">')
        if pairs[path] and not any(n.attrs.get('hreflang') == lang for n in doc_without_generated.all('link')):
            lines.append('<link rel="alternate" hreflang="' + lang + '" href="' + url + '">')
        images = doc.all('img')
        og_image = BASE + 'assets/img/og-default.png'
        og_image_alt = 'Disney Discovery'
        og = {'og:type': 'article' if article else 'website', 'og:site_name': 'Disney Discovery',
              'og:locale': 'en_US' if lang == 'en' else 'ja_JP', 'og:title': title,
              'og:description': description, 'og:url': url, 'og:image': og_image,
              'og:image:alt': og_image_alt,
              'twitter:card': 'summary_large_image', 'twitter:title': title,
              'twitter:description': description, 'twitter:image': og_image}
        for key, value in og.items():
            if not doc_without_generated.meta(key):
                attr = 'name' if key.startswith('twitter:') else 'property'
                lines.append('<meta ' + attr + '="' + key + '" content="' + html.escape(value, quote=True) + '">')
        graph = []
        if article:
            author_name = 'Teru' if lang == 'en' else 'てる'
            item = {'@type': 'Article', '@id': url + '#article', 'url': url,
                    'headline': doc.all('h1')[0].text.strip(), 'description': description,
                    'inLanguage': lang, 'mainEntityOfPage': url,
                    'author': {'@type': 'Person', 'name': author_name, 'url': BASE + 'profile.html'},
                    'publisher': {'@type': 'Organization', 'name': 'Disney Discovery', 'url': BASE}}
            pub_dates = doc.all('time', 'published-date') or (doc.all('time', 'experience-date') if path.startswith('journal/') else [])
            upd_dates = doc.all('time', 'updated-date')
            if pub_dates and pub_dates[0].attrs.get('datetime'):
                pub_iso = pub_dates[0].attrs['datetime']
                item['datePublished'] = pub_iso
                lines.append('<meta property="article:published_time" content="' + html.escape(pub_iso, quote=True) + '">')
            if upd_dates and upd_dates[0].attrs.get('datetime'):
                upd_iso = upd_dates[0].attrs['datetime']
                item['dateModified'] = upd_iso
                lines.append('<meta property="article:modified_time" content="' + html.escape(upd_iso, quote=True) + '">')
            if images:
                from urllib.parse import urljoin
                item['image'] = urljoin(url, images[0].attrs['src'])
            graph.append(item)
        if path == 'en/articles/index.html':
            graph.append({'@type': 'CollectionPage', '@id': url + '#collection',
                          'url': url, 'name': doc.all('h1')[0].text.strip(),
                          'description': description, 'inLanguage': lang})
        # Use the visible breadcrumb; do not invent publication dates or translations.
        crumbs = doc.all('nav', 'breadcrumb')
        if crumbs and path != '404.html' and path != 'articles/index.html':
            from urllib.parse import urljoin
            nav = crumbs[0]
            items = [{'@type': 'ListItem', 'position': i + 1, 'name': a.text.strip(),
                      'item': urljoin(url, a.attrs['href'])} for i, a in enumerate(nav.all('a'))]
            items.append({'@type': 'ListItem', 'position': len(items) + 1,
                          'name': nav.text.split('›')[-1].strip(), 'item': url})
            graph.append({'@type': 'BreadcrumbList', 'itemListElement': items})
        if graph:
            lines.append('<script type="application/ld+json">\n' + json.dumps(
                {'@context': 'https://schema.org', '@graph': graph}, ensure_ascii=False, indent=2).replace('<', '\\u003c') + '\n</script>')
        # A meta policy works on Pages; frame-ancestors and other HTTP-only headers need host support.
        before_policy = clean.replace('</head>', '\n'.join(lines) + '\n</head>', 1)
        hashes = []
        for attributes, content in re.findall(r'<script\b([^>]*)>([\s\S]*?)</script>', before_policy):
            if 'src=' not in attributes:
                hashes.append("'sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode() + "'")
        policy = "default-src 'self'; script-src 'self'" + (' ' + ' '.join(hashes) if hashes else '') + "; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'none'"
        # CSP goes before resources, while Open Graph and JSON-LD stay at the end of head.
        csp_re = r'\n?<meta http-equiv="Content-Security-Policy" content="[^"]*">\n?'
        clean = re.sub(csp_re, '', clean)
        csp = '<meta http-equiv="Content-Security-Policy" content="' + html.escape(policy, quote=True) + '">'
        clean = re.sub(r'(<meta charset="utf-8">)', r'\1\n' + csp + '\n', clean, count=1)
        if article:
            if clean.count('</article>') != 1:
                raise ValueError(path + ': an article page needs exactly one <article> for the share link')
            clean = clean.replace('</article>', share_block(doc.all('h1')[0].text.strip(), url, lang) + '</article>')
        result = clean.replace('</head>', '\n' + START + '\n' + '\n'.join(lines) + '\n' + END + '\n</head>', 1)
        if result != source:
            changed.append(path)
            if not check:
                (ROOT / path).write_text(result)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    changed = sync(args.check)
    print(('Out-of-date' if args.check else 'Updated') + ' metadata: ' + str(len(changed)) + ' pages')
    if args.check and changed:
        print('\n'.join(changed))
        raise SystemExit(1)
