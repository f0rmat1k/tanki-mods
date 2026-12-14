def log(message):
    if isinstance(message, unicode):
        message = message.encode('utf-8')
    print('[VEGETATION] ' + str(message))
    return
