# Lesson 01 — Open the project and understand what runs

**Goal:** start the existing Vite app, find the React entry point, and make one safe visible change.

You do not need to understand TypeScript yet. We will learn enough to navigate the files.

## 1. Check your tools

Open the VS Code terminal: **Terminal → New Terminal**.

Run:

    node -v
    npm -v

If both commands print version numbers, continue. If a command is not found, stop and send me the exact terminal output. Do not randomly install several Node versions.

## 2. Open the repository folder

If you have not downloaded it yet, clone it:

    git clone https://github.com/SkyPerfectNL/vadarod-ai-banking.git

Then open the repository folder `vadarod-ai-banking` in VS Code. The frontend lives inside the `frontend` subfolder.

In the terminal:

    cd frontend
    npm install
    npm run dev

Vite prints a local address, usually `http://localhost:5173`. Open that address in your browser. Keep the terminal running while you work. Stop the server with Ctrl+C.

## 3. Understand the four important files

### package.json
This is the project's instruction card for npm. It lists dependencies and commands.

- `npm install` reads it and downloads dependencies into `node_modules`.
- `npm run dev` runs the `dev` script.
- `npm run build` checks TypeScript and creates a production build.

### index.html
This is the HTML page that contains the root element:

    <div id="root"></div>

React will put the application inside this element.

### src/main.tsx
This is the entry point. It finds the element with id `root`, then asks React to render the `App` component inside it. It also imports the global CSS file.

### src/App.tsx
This is the main React component. For now it contains a small chat form and a request to the backend. We will gradually replace the starter screen with the VADAROD workspace.

### src/style.css
This file contains the visual rules: colours, spacing, borders, layout and responsive styles.

## 4. Your first safe change

Open `src/App.tsx`. Find:

    <h1>AI Banking Assistant</h1>

Change the text to:

    <h1>VADAROD Workspace</h1>

Save the file. Vite should refresh the browser automatically.

Now open `src/style.css`. Find the `h1` rule and change its font size to:

    font-size: clamp(36px, 7vw, 64px);

Save and observe the result.

## 5. What just happened?

- JSX in App.tsx describes which interface elements React should display.
- CSS in style.css describes how those elements look.
- Vite watches your files and refreshes the browser when you save.
- You changed the content and its appearance separately.

## 6. Mini-exercises

Do these yourself, without asking AI to write the whole file:

1. Change the subtitle under the heading to `Business Banking Intelligence`.
2. Find the `.panel` rule and increase its padding by 4 pixels.
3. Change the page background colour in `:root`.
4. Add a short paragraph under the existing title with the text `Ваш бизнес. Меньше рутины.`

After each change, save and check the browser.

## 7. Check your understanding

Try answering in your own words:
1. What is the difference between App.tsx and style.css?
2. What does `npm run dev` do?
3. Why does main.tsx import App?
4. If text is correct but spacing looks wrong, which file would you inspect first?

Send me your answers and any terminal error. We will review them before moving to Lesson 02.

## Important
Do not edit API logic or payment-related code during this first lesson. The goal is to get comfortable with the project structure and the browser feedback loop.
