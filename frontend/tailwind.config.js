/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#071226",
          900: "#0B1B3A",
          800: "#132B5E",
          700: "#1E3A7A",
        },
        canvas: "#F4F7FA",
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', '"Inter"', "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};
