function edit(doc) {
  switch (doc.state) {
    case 'draft': return {...doc,last:'edit.revise'}
    case 'fresh': return {...doc,state:'draft',last:'edit.reset'}
    default: return null
  }
}

export { edit };
