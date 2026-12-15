function approve(doc) {
  if (doc.state !== 'draft') return null
  return {...doc,state:'fresh',last:'approve.accept'}
}

export { approve };
