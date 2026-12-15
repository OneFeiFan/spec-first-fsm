function notify(queue) {
  return [...queue,'收到稿件发布通知']
}

function deliver(doc) {
  return {...doc,state:'live',last:'publish.send',messages:notify(doc.messages)}
}

function publish(doc) {
  if (doc.state==='fresh') return deliver(doc)
  if (doc.state==='live') return {...doc,last:'publish.ack'}
  return null
}

export { publish };
