# paper trading lab

little paper trading simulator that runs on your own pc
you get a fake 10k account and it replays price data so you can practice placing orders and try out some strategies
no real money no broker nothing leaves your computer

## what you need

- windows 10 or 11
- python 3.12 or newer
- node 20.19 or newer

when you install python tick the add to path box

## how to run it

- clone it or just download the zip from the green code button and unzip it

```
git clone https://github.com/Iockheed/paper-trading-platform.git
```

- double click install.bat and wait till it says its done you only do this once
- double click start.bat
- it opens http://127.0.0.1:8000 in your browser if it doesnt just paste that in
- press start at the top and thats it

to stop it press ctrl c in the black window everything gets saved for next time

## stuff to know

- theres no .env in the repo on purpose install.bat makes it for you from .env.example you dont need any api keys
- the sample data in data/sample is made up so the results dont mean anything for real markets
- its only meant for localhost dont open it up to the internet it has no login
- you can change balance fees risk limits etc in the settings page
- the pine folder has tradingview versions of the strategies if you want to look at them they arent connected to the app
- this is just for learning its not investment advice and none of the strategies are supposed to make money

## if something breaks

- python or node not found means theyre not in your path reinstall and tick the box then open a new window
- port 8000 already in use means something else is running on it close it or change APP_PORT in .env
- logs are in the logs page inside the app
